#!/usr/bin/env bash
# Spike: does OpenUpgrade carry a Community 16.0 database with l10n_nl to 19.0?
# Usage: docs/spikes/l10n_nl.sh <workdir>
# <workdir> must hold OpenUpgrade checkouts ou-17.0, ou-18.0, ou-19.0 and an
# openupgradelib checkout (see docs/spikes/l10n_nl.md). Containers are named
# spmig-*, every docker run goes through one lock, and everything started here
# is removed at the end. Exits non-zero when a hop fails.
set -euo pipefail
WORK=$(cd "$1" && pwd)
LOCK=${SPIKE_LOCK:-/tmp/spmig.lock}
REG=${SPIKE_REGISTRY:-mirror.gcr.io/library}
NET=spmig-net DB=spmig-db VOL=spmig-data NAME=spmig
d() { flock "$LOCK" docker "$@"; }
cleanup() { docker rm -f "$DB" >/dev/null 2>&1 || true; docker network rm "$NET" >/dev/null 2>&1 || true; docker volume rm "$VOL" >/dev/null 2>&1 || true; }
trap cleanup EXIT
cleanup
docker network create "$NET" >/dev/null
docker volume create "$VOL" >/dev/null
d run -d --name "$DB" --network "$NET" -e POSTGRES_USER=odoo -e POSTGRES_PASSWORD=odoo -e POSTGRES_DB=postgres "$REG/postgres:16" >/dev/null
until docker exec "$DB" pg_isready -U odoo >/dev/null 2>&1; do sleep 1; done

DBARGS=(--db_host="$DB" --db_user=odoo --db_password=odoo -d "$NAME" --data-dir=/var/lib/odoo --stop-after-init --no-http)
odoo() { # odoo <series> <extra docker args...> -- <odoo args...>
  local series=$1; shift; local extra=()
  while [[ $1 != -- ]]; do extra+=("$1"); shift; done; shift
  d run --rm --network "$NET" -v "$VOL:/var/lib/odoo" "${extra[@]}" --entrypoint /usr/bin/odoo "$REG/odoo:$series" "${DBARGS[@]}" "$@"
}
oshell() { # oshell <series>, script on stdin
  d run --rm -i --network "$NET" -v "$VOL:/var/lib/odoo" --entrypoint /usr/bin/odoo "$REG/odoo:$1" \
    shell --db_host="$DB" --db_user=odoo --db_password=odoo -d "$NAME" --data-dir=/var/lib/odoo --no-http --log-level=warn
}
psql() { docker exec -i "$DB" psql -U odoo -d "$NAME" -At "$@"; }
counts() {
  echo "--- $1"
  for t in res_partner res_company account_account account_tax account_move account_move_line sale_order stock_move ir_attachment; do
    printf '%-20s %s\n' "$t" "$(psql -c "select count(*) from $t")"
  done
  printf '%-20s %s\n' modules "$(psql -c "select count(*) from ir_module_module where state='installed'")"
  printf '%-20s %s\n' l10n_nl "$(psql -c "select state||' '||latest_version from ir_module_module where name='l10n_nl'")"
  printf '%-20s %s\n' not_installed_ok "$(psql -c "select string_agg(name||':'||state, ',') from ir_module_module where state in ('to upgrade','to install','to remove')")"
  printf '%-20s %s\n' kvk_on_partner "$(psql -c "select string_agg(column_name, ',') from information_schema.columns where table_name='res_partner' and column_name ~ 'kvk|oin|company_registry'")"
  printf '%-20s %s\n' partners_no_xmlid "$(psql -c "select count(*) from res_partner p where not exists (select 1 from ir_model_data d where d.model='res.partner' and d.res_id=p.id)")"
  printf '%-20s %s\n' kvk_values "$(psql -c "select 'company_registry='||coalesce(company_registry,'')||' l10n_nl_kvk='||coalesce(l10n_nl_kvk,'')||' l10n_nl_oin='||coalesce(l10n_nl_oin,'') from res_partner where name='Spike BV'" 2>/dev/null || true)"
  printf '%-20s %s\n' invoice "$(psql -c "select m.name||' '||m.state||' '||m.amount_total from account_move m join res_partner p on p.id=m.partner_id where p.name='Spike BV'" 2>/dev/null || true)"
}

echo "=== 16.0: base with demo data, company in NL"
time odoo 16.0 -- -i base
# res_company.country_id is the company partner's (a related field), so the partner is where NL goes.
psql -c "update res_partner set country_id=(select id from res_country where code='NL') where id=(select partner_id from res_company where id=1);"
echo "=== 16.0: account, sale_management, stock, l10n_nl"
time odoo 16.0 -- -i account,sale_management,stock,l10n_nl
oshell 16.0 <<'PY'
nl = env.ref('base.nl')
p = env['res.partner'].create({'name': 'Spike BV', 'is_company': True, 'country_id': nl.id, 'l10n_nl_kvk': '12345678', 'l10n_nl_oin': '00000001234567890000'})
tax = env['account.tax'].search([('company_id', '=', env.company.id), ('type_tax_use', '=', 'sale'), ('amount', '=', 21)], limit=1)
product = env['product.product'].search([('sale_ok', '=', True)], limit=1)
inv = env['account.move'].create({'move_type': 'out_invoice', 'partner_id': p.id, 'invoice_line_ids': [(0, 0, {'product_id': product.id, 'quantity': 2, 'price_unit': 100, 'tax_ids': [(6, 0, tax.ids)]})]})
inv.action_post()
print('SPIKE chart', env.company.chart_template_id.get_external_id(), 'tax', tax.name, 'invoice', inv.name, inv.amount_total)
env.cr.commit()
PY
counts "16.0 before"

for series in 17.0 18.0 19.0; do
  echo "=== OpenUpgrade $series"
  OU=/ou
  # The official images do not agree on the odoo user's uid (101 on 16 and 17,
  # 100 on 18 and 19), so the filestore is handed to the next image's user.
  d run --rm -v "$VOL:/var/lib/odoo" --user root --entrypoint chown "$REG/odoo:$series" -R odoo:odoo /var/lib/odoo
  start=$(date +%s)
  if odoo "$series" -v "$WORK/ou-$series:$OU:ro" -v "$WORK/openupgradelib:/oulib:ro" -e PYTHONPATH=/oulib -- \
      --addons-path="/usr/lib/python3/dist-packages/odoo/addons,$OU" \
      --upgrade-path="$OU/openupgrade_scripts/scripts" \
      --update=all --load=base,web,openupgrade_framework --log-level=info \
      > "$WORK/hop-$series.log" 2>&1; then rc=0; else rc=$?; fi
  echo "exit $rc after $(( $(date +%s) - start ))s; log $WORK/hop-$series.log"
  grep -cE " (ERROR|CRITICAL) " "$WORK/hop-$series.log" | sed 's/^/error lines: /' || true
  grep -E " (ERROR|CRITICAL) " "$WORK/hop-$series.log" | cut -c1-300 | head -20 || true
  grep -E " WARNING .*l10n_nl" "$WORK/hop-$series.log" | cut -c1-300 | head -10 || true
  counts "$series after"
  [[ $rc == 0 ]] || exit $rc
done
echo "=== 19.0 answers: tax and the invoice through the ORM"
oshell 19.0 <<'PY'
inv = env['account.move'].search([('partner_id.name', '=', 'Spike BV')])
print('SPIKE invoice', inv.name, inv.state, inv.amount_total, [t.name for t in inv.invoice_line_ids.tax_ids])
print('SPIKE chart', env.company.chart_template, 'country', env.company.country_id.code)
print('SPIKE taxes', env['account.tax'].search_count([('company_id', '=', env.company.id)]))
PY
echo SPIKE DONE
