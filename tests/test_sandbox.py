from sandbox.patch_applier import PatchApplier


def test_gitlab_clone_url_uses_oauth_token_before_host():
    url = PatchApplier.gitlab_clone_url(
        "https://gitlab.com",
        "group/project",
        "glpat-token/with:special",
    )

    assert url == "https://oauth2:glpat-token%2Fwith%3Aspecial@gitlab.com/group/project.git"
