-- Preserve earlier execution results while allowing tasks without a child exit.
ALTER TABLE executions RENAME COLUMN exit_code TO result_code;
ALTER TABLE executions ADD COLUMN exit_code INTEGER;
UPDATE executions SET exit_code = result_code;
