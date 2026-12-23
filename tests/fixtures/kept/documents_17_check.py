env = env(context=dict(env.context, active_test=False))
Folder, File = env["dms.directory"], env["dms.file"]
rowan, sky, robin, bo = (env["res.users"].browse(i) for i in range(9001, 9005))
files = File.search([])
assert len(files) == 7
of = {f.name: f for f in files}


def sees(user, model="dms.file"):
    old = [("create_date", "<", "2023-01-01")]
    return set(env[model].with_user(user).search(old).mapped("name"))


# who had the app has it, and nobody else: Robin only made files
user, manager = env.ref("dms.group_dms_user"), env.ref("dms.group_dms_manager")
assert (rowan | sky) <= user.user_ids and robin not in user.all_user_ids
assert bo in manager.user_ids and not (rowan | sky | robin) & manager.all_user_ids

# the tree and its tags
assert of["finance.txt"].directory_id.complete_name == "Internal / Finance"
assert of["finance.txt"].tag_ids.category_id.name == "Status"

# who sees what: by the groups of the folder, also those that are gone now
assert sees(rowan) == {"all.txt", "mine.txt", "rules.txt", "payslip.txt", "homework.txt"}, sees(
    rowan
)
assert sees(sky) == {"all.txt", "finance.txt", "rules.txt", "homework.txt"}, sees(sky)
assert sees(robin) == set(), sees(robin)
assert sees(bo) == set(of), sees(bo)
assert sees(robin, "dms.directory") == {"Own"}, sees(robin, "dms.directory")

# and who changes what
rules, homework = of["rules.txt"], of["homework.txt"]
assert rules.with_user(bo).has_access("write") and not rules.with_user(sky).has_access("write")
assert homework.with_user(rowan).has_access("write") and not homework.with_user(sky).has_access(
    "write"
)
assert of["payslip.txt"].with_user(rowan).has_access("write")
assert of["all.txt"].with_user(bo).has_access("unlink")
assert not of["all.txt"].with_user(rowan).has_access("unlink")
env.cr.rollback()
