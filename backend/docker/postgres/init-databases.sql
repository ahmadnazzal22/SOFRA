CREATE DATABASE sofra_test OWNER sofra;

\connect sofra_dev
CREATE EXTENSION IF NOT EXISTS postgis;

\connect sofra_test
CREATE EXTENSION IF NOT EXISTS postgis;
