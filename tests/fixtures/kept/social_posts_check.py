posts = {p.message: p for p in env["social.post"].search([])}
assert {m: p.state for m, p in posts.items()} == {
    "Old news": "published", "To come": "draft", "Idea": "draft"}  # fmt: skip
old = posts["Old news"]
assert old.pan_history and str(old.published_date) == "2025-04-01 09:00:00"
assert old.campaign_id.title == "Easter" and len(old.image_ids) == 1
assert (old.pan_impressions, old.pan_interactions) == (910, 41)
lines = {x.pan_platform: x for x in old.post_account_ids}
assert set(lines) == {"Facebook", "LinkedIn"} and not old.post_account_ids.account_id
assert lines["Facebook"].post_account_url == "https://example.com/1"
assert not lines["LinkedIn"].post_account_url  # only a real address
assert str(posts["To come"].send_post_date) == "2030-01-01 09:00:00"
assert not posts["To come"].post_account_ids and not posts["To come"].pan_history
assert not env["social.account"].search_count([])
env.cr.execute("SELECT count(*) FROM social_post WHERE state NOT IN ('published', 'draft')")
assert env.cr.fetchone() == (0,)
assert "HUSH" not in " ".join(said)
