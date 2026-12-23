"""Step 10 re-review: the process that `make worker` starts runs a job."""

from tests.conftest import PostgresServer
from tests.integration.evidence import add_event, relay_all
from tests.integration.scene import add_scene
from tests.integration.worker.harness import forget_jobs, jobs
from tests.processes import environment, running, wait_until


def test_the_real_worker_process_runs_a_job(migrated_server: PostgresServer) -> None:
    forget_jobs(migrated_server)
    scene = add_scene(migrated_server, mode="PAUSED")
    add_event(scene, "call 98765 43210")
    relay_all(migrated_server)
    with running(environment(migrated_server), "cybertrace.worker"):
        # Extraction runs first. The job it queues waits for step 18.
        wait_until(lambda: jobs(scene)[0][0] == "COMPLETE", 30)
