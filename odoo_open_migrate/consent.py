"""The person's yes before a job starts: once per job, given on the screen only.

A backup holds a company's data. Before anything acts on it, the person
who uploaded it confirms `TEXT` with a checkbox above Start. It is recorded
on the job as `report.consent` (`text`, `sub`, `door`, `at`) and asked for
again on no later start or retry of that job.

Only a signed-in screen session may record it (`door` "screen": the API
checks the session, a JSON body and the site's own Origin). In local mode
(no OIDC, loopback only, for self-hosters) nothing tells a person from a
script on the same machine, so it is recorded as `door` "local". A bearer
token is the API or an AI over MCP, and an AI cannot say yes for the person:
its start without a recorded consent is refused `consent_needed`, and the
MCP tool hands back the job's screen link where the person ticks the box.

`TEXT` is a draft for legal review (run through the humanizer, 2026-12-22).
"""

from .job import Job, PipelineError, now

# Draft for legal review: the owner sets the final words.
TEXT = "I have the right to upload this backup, and I am responsible for what is in it."
NEEDED = "consent_needed"
DOORS = ("screen", "local")  # who may record it: the signed-in screen, or local use
TICK_FIRST = "Tick the box above Start on this job's screen first."
SCREEN_ONLY = (
    "This needs the person's own tick on the job's screen, which an API call cannot give. "
    "Open the job's screen and tick the box above Start."
)


def given(job: Job) -> bool:
    c = job.report.get("consent")
    return isinstance(c, dict) and bool(c.get("sub")) and bool(c.get("at"))


def take(job: Job, consent: bool, door: str, sub: str) -> None:
    """Record the person's yes on `job` once, or refuse `consent_needed`."""
    if given(job):
        return
    if not consent:
        raise PipelineError(NEEDED, TICK_FIRST, 409)
    if door not in DOORS:
        raise PipelineError(NEEDED, SCREEN_ONLY, 403)
    job.report["consent"] = {"text": TEXT, "sub": sub, "door": door, "at": now()}


def screen_link(base: str, job_id: str) -> str:
    return f"{base.rstrip('/')}/#job={job_id}"


def for_ai(base: str, job_id: str) -> str:
    """The sentence an AI gets back: what the person does, and where."""
    return (
        "The person has to confirm, once, that they have the right to upload this backup "
        f"and are responsible for its contents. Ask them to open {screen_link(base, job_id)}, "
        "tick the box above Start and press Start. You cannot do this for them."
    )
