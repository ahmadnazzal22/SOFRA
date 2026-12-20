. (Join-Path $PSScriptRoot 'DatabaseCommon.ps1')

$evidenceDir = Join-Path $script:DatabaseRoot 'artifacts'
if (-not (Test-Path -LiteralPath $evidenceDir)) {
    New-Item -ItemType Directory -Path $evidenceDir | Out-Null
}
$stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')
$evidencePath = Join-Path $evidenceDir "extension_verification_$stamp.txt"

$lines = [System.Collections.Generic.List[string]]::new()
$failures = [System.Collections.Generic.List[string]]::new()
$marker = 'sofra_pgs_probe_20261120'

function Add-Check {
    param(
        [Parameter(Mandatory)][string]$Name,
        [Parameter(Mandatory)][AllowEmptyString()][string[]]$Actual,
        [Parameter(Mandatory)][string]$Pattern
    )
    $actualText = ($Actual -join ' | ')
    $script:lines.Add("$Name=$actualText")
    if ($actualText -notmatch $Pattern) {
        $script:failures.Add("$Name did not match /$Pattern/: $actualText")
    }
}

foreach ($db in @('sofra_dev', 'sofra_test')) {
    $lines.Add("DATABASE=$db")

    Add-Check "$db.identity" (Invoke-DatabaseSql -Database $db -Sql @'
SELECT current_database() || '|' || current_setting('server_version');
'@) '^sofra_(dev|test)\|18\.7'

    Add-Check "$db.encoding_timezone" (Invoke-DatabaseSql -Database $db -Sql @'
SELECT pg_encoding_to_char(encoding) || '|' || datcollate FROM pg_database WHERE datname = current_database();
'@) '^UTF8\|'
    Add-Check "$db.timezone" (Invoke-DatabaseSql -Database $db -Sql 'SHOW timezone;') '^UTC$'

    Add-Check "$db.extensions" (Invoke-DatabaseSql -Database $db -Sql @'
SELECT string_agg(extname || '=' || extversion, ',' ORDER BY extname)
FROM pg_extension
WHERE extname IN ('postgis','vector','pg_stat_statements','pg_trgm','unaccent','btree_gin','btree_gist');
'@) '(?=.*postgis=3\.7\.)(?=.*vector=0\.8\.7)(?=.*pg_stat_statements=)(?=.*pg_trgm=)(?=.*unaccent=)(?=.*btree_gin=)(?=.*btree_gist=)'

    Add-Check "$db.postgis_version" (Invoke-DatabaseSql -Database $db -Sql 'SELECT PostGIS_Version();') '^3\.7'
    Add-Check "$db.postgis_srid_4326" (Invoke-DatabaseSql -Database $db -Sql @'
SELECT count(*)::text FROM spatial_ref_sys WHERE srid = 4326;
'@) '^1$'

    Add-Check "$db.postgis_functions" (Invoke-DatabaseSql -Database $db -Sql @'
DO $$
DECLARE
    probe geometry;
BEGIN
    CREATE TEMP TABLE sofra_postgis_probe(g geometry(Point, 4326)) ON COMMIT DROP;
    INSERT INTO sofra_postgis_probe(g)
    VALUES (ST_SetSRID(ST_MakePoint(0, 0), 4326));
    CREATE INDEX sofra_postgis_probe_gist ON sofra_postgis_probe USING gist (g);
    SELECT g INTO probe FROM sofra_postgis_probe;
    IF ST_SRID(probe) <> 4326 OR ST_X(probe) <> 0 OR ST_Y(probe) <> 0 THEN
        RAISE EXCEPTION 'PostGIS geometry probe returned an unexpected value';
    END IF;
    IF (SELECT count(*) FROM sofra_postgis_probe
        WHERE ST_DWithin(g, ST_SetSRID(ST_MakePoint(0, 0), 4326), 1)) <> 1 THEN
        RAISE EXCEPTION 'PostGIS ST_DWithin probe failed';
    END IF;
END $$;
SELECT 'OK';
'@) '^OK$'

    Add-Check "$db.vector_function" (Invoke-DatabaseSql -Database $db -Sql @'
SELECT ('[1,2,3]'::vector <-> '[1,2,4]'::vector)::text;
'@) '^1(\.0+)?$'

    Add-Check "$db.vector_hnsw_index" (Invoke-DatabaseSql -Database $db -Sql @'
DO $$
BEGIN
    CREATE TEMP TABLE sofra_vector_probe(v vector(3)) ON COMMIT DROP;
    INSERT INTO sofra_vector_probe(v) VALUES ('[1,2,3]'::vector);
    CREATE INDEX sofra_vector_probe_hnsw ON sofra_vector_probe USING hnsw (v vector_cosine_ops);
    IF (SELECT count(*) FROM sofra_vector_probe) <> 1 THEN
        RAISE EXCEPTION 'pgvector probe row missing';
    END IF;
END $$;
SELECT 'OK';
'@) '^OK$'

    Add-Check "$db.text_search_functions" (Invoke-DatabaseSql -Database $db -Sql @'
SELECT CASE
    WHEN similarity('sofra', 'sofraa') > 0.5
     AND 'sofra' % 'sofraa'
     AND unaccent(U&'caf\00e9') = 'cafe'
    THEN 'OK' ELSE 'FAIL' END;
'@) '^OK$'

    Add-Check "$db.btree_access_methods" (Invoke-DatabaseSql -Database $db -Sql @'
DO $$
BEGIN
    CREATE TEMP TABLE sofra_btree_probe(i integer, t text) ON COMMIT DROP;
    INSERT INTO sofra_btree_probe(i, t) VALUES (1, 'sofra');
    CREATE INDEX sofra_btree_probe_gin ON sofra_btree_probe USING gin (i, t);
    CREATE INDEX sofra_btree_probe_gist ON sofra_btree_probe USING gist (i, t);
END $$;
SELECT 'OK';
'@) '^OK$'

    $null = Invoke-DatabaseSql -Database $db -Sql "SELECT 1 AS $marker;"
    Add-Check "$db.pg_stat_statements_visibility" (Invoke-DatabaseSql -Database $db -Sql @"
SELECT CASE WHEN count(*) > 0 THEN 'OK' ELSE 'FAIL' END
FROM pg_stat_statements
WHERE query LIKE '%$marker%';
"@) '^OK$'
}

Add-Check 'postgres.pg_cron_extension' (Invoke-DatabaseSql -Database postgres -Sql @'
SELECT extversion FROM pg_extension WHERE extname = 'pg_cron';
'@) '^1\.6'

Add-Check 'postgres.pg_cron_scheduler' (Invoke-DatabaseSql -Database postgres -Sql @'
SELECT count(*)::text FROM pg_stat_activity WHERE backend_type = 'pg_cron launcher';
'@) '^[1-9][0-9]*$'

Add-Check 'postgres.pg_cron_job_table' (Invoke-DatabaseSql -Database postgres -Sql @'
SELECT count(*)::text FROM cron.job;
'@) '^0$'

# A reversible no-op scheduling probe proves schedule/unschedule work without
# leaving any job behind. The cleanup runs first to handle interrupted attempts.
Add-Check 'postgres.pg_cron_schedule_roundtrip' (Invoke-DatabaseSql -Database postgres -Sql @'
SELECT cron.unschedule('sofra_extension_probe') WHERE EXISTS (
    SELECT 1 FROM cron.job WHERE jobname = 'sofra_extension_probe'
);
SELECT cron.schedule('sofra_extension_probe', '0 * * * *', 'SELECT 1');
SELECT cron.unschedule('sofra_extension_probe') WHERE EXISTS (
    SELECT 1 FROM cron.job WHERE jobname = 'sofra_extension_probe'
);
SELECT CASE WHEN count(*) = 0 THEN 'OK' ELSE 'FAIL' END
FROM cron.job WHERE jobname = 'sofra_extension_probe';
'@) 'OK$'

Add-Check 'postgres.pg_cron_jobs_after_probe' (Invoke-DatabaseSql -Database postgres -Sql @'
SELECT count(*)::text FROM cron.job;
'@) '^0$'

[System.IO.File]::WriteAllText(
    $evidencePath,
    (($lines -join [Environment]::NewLine) + [Environment]::NewLine),
    (New-Object System.Text.UTF8Encoding($false))
)

if ($failures.Count -gt 0) {
    $lines.Add('RESULT=FAIL')
    $failures | ForEach-Object { $lines.Add("FAILURE=$_"); Write-Error $_ }
    [System.IO.File]::WriteAllText(
        $evidencePath,
        (($lines -join [Environment]::NewLine) + [Environment]::NewLine),
        (New-Object System.Text.UTF8Encoding($false))
    )
    exit 1
}

$lines.Add('RESULT=PASS')
[System.IO.File]::WriteAllText(
    $evidencePath,
    (($lines -join [Environment]::NewLine) + [Environment]::NewLine),
    (New-Object System.Text.UTF8Encoding($false))
)
Write-Host "EXTENSION_VERIFICATION_PASSED $evidencePath"
