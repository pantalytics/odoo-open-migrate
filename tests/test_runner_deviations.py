"""Our own steps on a hop (deviations/) in the Docker runner, and leaving one out."""

from fake_docker import fix

from odoo_open_migrate import deviations


def test_a_recipe_leaves_our_own_step_out(docker, runner, job):
    own = deviations.for_hop("18.0 to 19.0")[0]
    post = [fix("skip", own.name, when="post"), fix("sql", "UPDATE c SET d = 2;", when="post")]
    result = runner.hop(job, ("18.0", "19.0"), [], post, [], False)
    assert result.ok, result.error_tail
    assert own.sql() not in docker.psql_inputs() and "UPDATE c SET d = 2;" in docker.psql_inputs()
    assert f"own step {own.name} left out by the recipe" in result.log.read_text()


def test_leaving_a_step_out_leaves_out_both_its_parts(docker, runner, job):
    (own,) = [d for d in deviations.ALL if d.name == "purchase_lock_19"]
    result = runner.hop(job, ("18.0", "19.0"), [], [fix("skip", own.name, when="post")], [], False)
    assert result.ok, result.error_tail
    assert not {own.sql(), own.pre_sql()} & set(docker.psql_inputs())


def test_our_own_steps_run_on_their_hop_only(docker, runner, job):
    assert runner.hop(job, ("17.0", "18.0"), [], [], [], False).ok
    assert deviations.for_hop("18.0 to 19.0")[0].sql() not in docker.psql_inputs()


def test_the_part_before_openupgrade_runs_first_and_a_skip_leaves_both_out(docker, runner, job):
    own = next(d for d in deviations.for_hop("16.0 to 17.0") if d.pre_sql() and d.sql())
    pre = [fix("sql", "UPDATE a SET b = 1;")]
    result = runner.hop(job, ("16.0", "17.0"), pre, [], [], False)
    assert result.ok, result.error_tail
    log = result.log.read_text()
    order = [
        f"own step {own.name}, before",
        "pre fix",
        "oom: openupgrade",
        f"own step {own.name}\n",
    ]
    places = [log.index(words) for words in order]
    assert places == sorted(places)
    inputs = docker.psql_inputs()
    assert inputs.count(own.pre_sql()) == inputs.count(own.sql()) == 1
    docker.calls.clear()
    assert runner.hop(job, ("16.0", "17.0"), [], [fix("skip", own.name, when="post")], [], False).ok
    assert own.pre_sql() not in docker.psql_inputs() and own.sql() not in docker.psql_inputs()
