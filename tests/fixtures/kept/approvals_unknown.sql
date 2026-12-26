-- Approvals of a version that keeps a request's status somewhere else: nothing may be guessed.
CREATE TABLE oom_enterprise.e_approval_category (id int, name jsonb);
INSERT INTO oom_enterprise.e_approval_category VALUES (1, '{"en_US": "Trip"}');
SELECT oom_enterprise.keep('approval_category');
CREATE TABLE oom_enterprise.e_approval_request (id int, category_id int, request_owner_id int, name text);
INSERT INTO oom_enterprise.e_approval_request VALUES (1, 1, 2, 'To the fair');
SELECT oom_enterprise.keep('approval_request');
