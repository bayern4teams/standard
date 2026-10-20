# Shared by check_new_todos.sh and check_docs_line.sh (F5: one definition of "source").
# Source = code, not tests, not docs. Python now; widen when other languages land.
SRC_GLOBS=('*.py' ':(exclude)tests/*' ':(exclude)test_*' ':(exclude)*_test.py')
