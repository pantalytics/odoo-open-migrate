Hand-written stand-ins for Enterprise modules, to test how a backup comes to Community.
They hold no code of Odoo Enterprise: only the names a database shows and the shapes that matter
here (own tables, columns on Community's tables, views, a view kind of their own, chatter). The
manifests say `OEEL-1` and Odoo's name because that is what a real backup's module table says and
what the tool looks at; the files themselves are AGPL-3 like the rest of this repository.

`customer.py` enters a customer's records in Helpdesk and Studio. `customer_all*.py` go on in the
same shell with every app that has a load script, linked to each other
(`scripts/try_enterprise.py <version> --all --open-apps`); `check_all.py` says what has to be in
the open apps afterwards, and `check_shop.py` the same for manufacturing
(tests/integration/test_docker_enterprise_all.py runs them).

`customer_all7.py` (from 18.0) makes loans, deferrals, automatic transfers, fiscal categories and a
bank connection, and works out in plain Python what every account has to be at each month end of the
coming year: from the plan, not from an app. `check_books.py` lets that year pass on the result, with
the scheduled actions of Odoo and Open Accounting, and compares. It also looks for the stand-in keys
to the bank (`KEY-`), which may be nowhere. It runs last. Only the last `customer_all*.py` prints
`CUSTOMER all ok`.

`customer_all9.py` makes appointments with bookings, approved and invoiced hours, and worksheets whose
design is a model made in the shell, as Studio would. `check_services.py` looks at them and then moves
a booking, stops the timer, invoices the rest and fills in a worksheet.

The names come from 19.0, and up to 18.0 those of `account_disallowed_expenses` are not verified.
