\set ON_ERROR_STOP on
-- Keep the password out of process arguments, psql output and error statements.
\setenv PGOPTIONS '-c log_min_error_statement=panic -c log_statement=none'
\set readable `test -s /run/anchor/reader_password && echo true || echo false`
\if :readable
\setenv ANCHOR_READER_PASSWORD `cat /run/anchor/reader_password`
\getenv reader_password ANCHOR_READER_PASSWORD
\setenv ANCHOR_READER_PASSWORD
\i /opt/demo/init.sql
\else
DO $$ BEGIN RAISE EXCEPTION 'Missing demo reader password'; END $$;
\endif
