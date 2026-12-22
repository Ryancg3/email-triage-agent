"""Runs the email agent for one web user."""

from itertools import islice

import anthropic
from django.utils import timezone
from google.auth.exceptions import RefreshError

from triage import pipeline
from triage import gmail
from triage import labels
from triage import run_context

from . import google_connect, label_sync
from .models import GoogleConnection, ProcessedEmail, User, user_labels

LOOKBACK = 100    # newest inbox ids to check for unprocessed emails
MAX_PER_RUN = 10  # emails handed to Claude per run
RUN_NOW_NEWEST = 5  # newest inbox emails "Run now" reprocesses, done or not
CATCH_UP_MAX = 200  # newest inbox emails since the chosen date that a catch-up looks at
CATCH_UP_DAYS = 30  # how far back a catch-up can start


def context(user: User) -> run_context.RunContext:
    """The user's Google account, settings and labels, for running the agent as them."""
    return run_context.RunContext(
        google_connect.credentials(user.google),
        user.work_start,
        user.work_end,
        # Accounts made before signup asked for names have none: fall back to the email's local part.
        first_name=user.first_name or user.email.split("@")[0],
        last_name=user.last_name,
        urgent_after_hours=user.urgent_after_hours,
        labels={labels.key(label.name): label.entry() for label in user_labels(user)},
    )


def run_user(user: User, rerun_newest: int = 0) -> None:
    """Process the user's new emails, or with rerun_newest, their newest that
    many inbox emails, even ones already processed or from before connecting.
    While a catch-up is on (user.catch_up_since), process the next batch of
    unprocessed inbox emails since then instead of only the new ones."""
    connection = user.google
    ctx = context(user)
    catch_up_since = None if rerun_newest else user.catch_up_since
    try:
        with run_context.use(ctx):
            if catch_up_since:
                if _catch_up(user, catch_up_since):
                    _end_catch_up(user, catch_up_since)
            else:
                _process_emails(user, connection, rerun_newest)
        connection.last_error = ""
    except RefreshError:
        connection.status = GoogleConnection.Status.RECONNECT_NEEDED
        connection.last_error = "Google access expired or was revoked. Reconnect Google."
    except Exception as e:
        connection.last_error = str(e)
    if catch_up_since and connection.last_error:
        # Stop rather than retry every few seconds; clicking again picks up where it left off.
        _end_catch_up(user, catch_up_since)
        connection.last_error = f"Catching up on missed emails stopped: {connection.last_error}"
    connection.last_run_at = timezone.now()
    # Only these fields: the push webhook writes others while the run is going.
    connection.save(update_fields=["status", "last_error", "last_run_at"])


def _label_names() -> list[str]:
    return [label["name"] for label in gmail.list_labels()]


def _end_catch_up(user: User, since) -> None:
    # Only the catch-up this run worked on: a new click during the run starts another.
    User.objects.filter(pk=user.pk, catch_up_since=since).update(catch_up_since=None)
    user.catch_up_since = None


def _catch_up(user: User, since) -> bool:
    """Process the next MAX_PER_RUN unprocessed inbox emails received since `since`,
    oldest first, ignoring the connected_at cutoff. True once none are left.
    The usual rules make it safe for old mail: emails older than
    actions.MAX_BLOCK_AGE get labels and drafts but no calendar block."""
    _check_labels(user)
    query = f"in:inbox after:{int(since.timestamp())}"
    ids = list(islice(gmail.search_ids(query), CATCH_UP_MAX))
    done = set(user.processed_emails.filter(message_id__in=ids).values_list("message_id", flat=True))
    todo = [message_id for message_id in reversed(ids) if message_id not in done]  # oldest first
    _process(user, todo[:MAX_PER_RUN])
    return len(todo) <= MAX_PER_RUN


def _check_labels(user: User) -> None:
    found = gmail.list_labels()
    if imported := label_sync.import_from_gmail(user, found):
        print(f"[labels] {user.email}: imported from Gmail: {', '.join(imported)}")
    label_names = [label["name"] for label in found]
    if not [name for name in label_names if "/" not in name]:
        raise RuntimeError("No labels in Gmail. Create the labels the agent should choose from.")
    for warning in labels.check(label_names):
        print(f"[labels] {user.email}: {warning}")


def _process_emails(user: User, connection: GoogleConnection, rerun_newest: int) -> None:
    _check_labels(user)
    if rerun_newest:
        ids = gmail.list_inbox_ids(rerun_newest)
        skipped = set(user.processed_emails.filter(
            message_id__in=ids, status=ProcessedEmail.Status.SKIPPED
        ).values_list("message_id", flat=True))
        todo = [message_id for message_id in reversed(ids) if message_id not in skipped]  # oldest first
    else:
        ids = gmail.list_inbox_ids(LOOKBACK, after=connection.connected_at)
        done = set(user.processed_emails.filter(message_id__in=ids).values_list("message_id", flat=True))
        todo = [message_id for message_id in reversed(ids) if message_id not in done][:MAX_PER_RUN]
    _process(user, todo)


def _process(user: User, todo: list[str]) -> None:
    for message_id in todo:
        record = ProcessedEmail(user=user, message_id=message_id)
        try:
            email = pipeline.Email(**gmail.get_email(message_id))
            record.subject = email.subject[:255]
            # Read per email, so a sub-label made for one email is reused by the next.
            result = pipeline.run(email, _label_names())
            record.labels = "\n".join(
                f"{label}/{sublabel}" if sublabel else label
                for label, sublabel in pipeline.pick_labels(result)
            )[:255]
            record.urgency = result.urgency
        except (RefreshError, anthropic.AnthropicError):
            raise  # not this email's fault: stop the run and retry it next time
        except Exception as e:
            record.status, record.error = ProcessedEmail.Status.ERROR, str(e)
        # A rerun replaces the earlier record, so the dashboard shows it as just processed.
        user.processed_emails.filter(message_id=message_id).delete()
        record.save()
