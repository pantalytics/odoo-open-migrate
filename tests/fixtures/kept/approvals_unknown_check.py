# approvals_unknown.sql: no request with a guessed status, and all of it in the export.
assert not env["pan.approval.request"].search_count([])
assert env["pan.approval.type"].search_count([]) == 4
env.cr.execute("SELECT count(*) FROM oom_enterprise.carried")
assert env.cr.fetchone() == (0,)
