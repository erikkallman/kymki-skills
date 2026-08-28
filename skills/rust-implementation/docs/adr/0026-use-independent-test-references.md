# Use independent test references

Expected scientific test results come from an Independent Reference rather than
reimplementing the same algorithm inside the test. When no independent answer
is available, tests use properties or relationships that the result must obey.
This can require extra reference work, but prevents a shared mistake from making
the implementation and its test agree.
