from tests.conftest import PostgresServer
from tests.integration.dispatch.harness import FakePlatform, change, dispatch, proposed_scene


def test_dispatch_holds_question_after_question_permission_is_removed(
    migrated_server: PostgresServer,
) -> None:
    scene = proposed_scene(migrated_server, draft="Which app did you use")
    change(
        scene,
        "UPDATE control.engagements SET allowed_actions = ARRAY['auto_reply'] WHERE case_id = %s",
    )
    platform = FakePlatform()
    dispatch(migrated_server, platform)
    assert platform.sent == []
