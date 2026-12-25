-- OPTIONAL DBA learning exercise. Not required by Alembic or any API.
-- Execute the CREATE statement only if this function name does not exist.
-- MySQL binary logging policy may require extra administrator privileges.
-- Do NOT enable log_bin_trust_function_creators globally for this exercise.
USE timesheet_db;

CREATE FUNCTION fn_ts_weekly_overtime(p_total_hours DECIMAL(18,2))
RETURNS DECIMAL(18,2)
DETERMINISTIC
NO SQL
SQL SECURITY INVOKER
RETURN CASE
    WHEN p_total_hours IS NULL OR p_total_hours < 0 THEN NULL
    ELSE GREATEST(p_total_hours - 40.00, 0.00)
END;

-- Expected 0.00, 0.00, 2.50, NULL; independent of application tables.
SELECT fn_ts_weekly_overtime(38.00) AS below_target,
       fn_ts_weekly_overtime(40.00) AS at_target,
       fn_ts_weekly_overtime(42.50) AS above_target,
       fn_ts_weekly_overtime(-1.00) AS invalid_hours;

-- To remove this optional exercise later (only if you created it):
-- DROP FUNCTION fn_ts_weekly_overtime;
