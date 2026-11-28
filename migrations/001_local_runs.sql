BEGIN;

CREATE SCHEMA IF NOT EXISTS cofounder;
REVOKE ALL ON SCHEMA cofounder FROM PUBLIC;

DO $$
DECLARE
    app_role text;
BEGIN
    FOR app_role IN SELECT rolname FROM pg_roles WHERE rolname IN ('anon', 'authenticated') LOOP
        EXECUTE format('REVOKE ALL ON SCHEMA cofounder FROM %I', app_role);
    END LOOP;

    IF to_regclass('cofounder.runs') IS NULL THEN
        CREATE TABLE cofounder.runs (
            run_id uuid PRIMARY KEY,
            created_at timestamptz NOT NULL DEFAULT now(),
            input jsonb NOT NULL,
            archive jsonb
        );
        CREATE INDEX runs_created_idx ON cofounder.runs (created_at DESC, run_id DESC);
        ALTER TABLE cofounder.runs ENABLE ROW LEVEL SECURITY;
        REVOKE ALL ON cofounder.runs FROM PUBLIC;

        -- Copy the latest saved result for each agent once, leaving the old tables intact.
        IF to_regclass('public.v1_runs') IS NOT NULL AND to_regclass('public.v1_artifacts') IS NOT NULL THEN
            INSERT INTO cofounder.runs (run_id, created_at, input, archive)
            SELECT run.run_id, run.created_at, run.input, jsonb_build_object(
                'completed_at', run.snapshot->'completed_at',
                'outcomes', COALESCE(results.outcomes, '{}'::jsonb)
            )
            FROM public.v1_runs AS run
            LEFT JOIN LATERAL (
                SELECT jsonb_object_agg(latest.agent, latest.outcome) AS outcomes
                FROM (
                    SELECT DISTINCT ON (ref.value->>'step_id')
                        ref.value->>'step_id' AS agent,
                        jsonb_build_object('status', 'succeeded', 'content', artifact.body->'content',
                            'legacy_research', artifact.body->'content'->'tool_evidence',
                            'warnings', CASE WHEN step.value->>'status' = 'partial'
                                THEN '["This saved result was marked incomplete."]'::jsonb
                                ELSE '[]'::jsonb END) AS outcome
                    FROM jsonb_array_elements(COALESCE(run.snapshot->'artifacts', '[]'::jsonb))
                        WITH ORDINALITY AS ref(value, position)
                    JOIN public.v1_artifacts AS artifact
                        ON artifact.run_id = run.run_id AND artifact.artifact_id = ref.value->>'artifact_id'
                    JOIN jsonb_array_elements(COALESCE(run.snapshot->'steps', '[]'::jsonb)) AS step(value)
                        ON step.value->>'step_id' = ref.value->>'step_id'
                    WHERE artifact.body->'content' IS NOT NULL
                        AND step.value->>'status' IN ('succeeded', 'partial')
                    ORDER BY ref.value->>'step_id', ref.position DESC
                ) AS latest
            ) AS results ON true;
        END IF;
    END IF;
END $$;

COMMIT;
