-- Separate databases for the automated tests, so they never touch the stack's own data (pg_phase2).
-- Tests drop and recreate every table for each test case.
CREATE DATABASE parking_guardian_test;
-- Used by the migration tests (they run Alembic from an empty schema).
CREATE DATABASE parking_guardian_migtest;
