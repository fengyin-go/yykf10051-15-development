# 测试默认使用独立 sqlite 文件，避免与本地 runtime 数据互相污染。
import os

os.environ.setdefault("WORKBENCH_DB", "/tmp/workbench-test.sqlite3")
