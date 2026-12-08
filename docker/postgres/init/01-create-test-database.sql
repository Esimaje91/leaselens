-- A separate database for the automated tests, so running them never touches development data.
-- Runs once, when the Postgres data volume is first initialised.
CREATE DATABASE leaselens_test OWNER leaselens;
