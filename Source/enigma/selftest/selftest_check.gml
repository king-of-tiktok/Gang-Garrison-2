// selftest_check(passed, name): log one result to selftest.log.
if (argument0)
{
    file_text_write_string(global.selftestLog, "PASS " + argument1);
}
else
{
    file_text_write_string(global.selftestLog, "FAIL " + argument1);
    global.selftestFails += 1;
}
file_text_writeln(global.selftestLog);
global.selftestCount += 1;
