-- Read-only inspection for MySQL Workbench. Run before AND after upgrade
-- on a representative database to compare chosen indexes and rows estimates.
USE timesheet_db;

SET @from_week = DATE_SUB(CURRENT_DATE, INTERVAL WEEKDAY(CURRENT_DATE) DAY);
SET @to_week = @from_week;
-- Change these date boundaries if the sample week contains no entries.
SET @manager_id = (SELECT MIN(id) FROM users WHERE role = 'manager' AND is_active = 1);

-- Existing/report-summary admin range predicate.
EXPLAIN FORMAT=JSON
SELECT s.status, COUNT(DISTINCT s.id), COALESCE(SUM(e.hours), 0)
FROM timesheets AS s
LEFT JOIN timesheet_entries AS e ON e.timesheet_id = s.id
WHERE s.week_start BETWEEN @from_week AND @to_week
GROUP BY s.status;

-- Existing/report-summary manager range predicate.
EXPLAIN FORMAT=JSON
SELECT s.status, COUNT(DISTINCT s.id), COALESCE(SUM(e.hours), 0)
FROM timesheets AS s
LEFT JOIN timesheet_entries AS e ON e.timesheet_id = s.id
WHERE s.approver_id = @manager_id AND s.week_start BETWEEN @from_week AND @to_week
GROUP BY s.status;

SHOW INDEX FROM timesheets;

-- An empty/small table may be cheaper to scan; compare with realistic data.
-- The two EXPLAIN queries isolate representative predicates, not the entire
-- procedure execution including role lookup and all alternative OR branches.
