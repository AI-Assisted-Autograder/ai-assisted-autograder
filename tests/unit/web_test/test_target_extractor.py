from app.target_extractor import extract_targets


def test_extracts_literal_target_from_both_real_api_calls():
    source = '''
ai_not_needed("calculator.py:add")
add_test_result("calculator.py:subtract", "FAIL", "Expected 2")
'''
    result = extract_targets(source)
    assert [target.identifier for target in result.targets] == [
        "calculator.py:add",
        "calculator.py:subtract",
    ]
    assert [target.call_name for target in result.targets] == [
        "ai_not_needed",
        "add_test_result",
    ]


def test_recognizes_namespaced_calls():
    result = extract_targets('client.ai_not_needed("src/calc.py")\nreporter.add_test_result("src/math.py", "PASS", None)')
    assert [target.identifier for target in result.targets] == ["src/calc.py", "src/math.py"]


def test_resolves_simple_string_variables_and_aliases():
    source = '''
TARGET_ADD = "calculator.py:add"
target = TARGET_ADD
ai_not_needed(target)
add_test_result(TARGET_ADD, "PASS", None)
'''
    result = extract_targets(source)
    assert [target.identifier for target in result.targets] == ["calculator.py:add"]


def test_keyword_target_argument_is_supported():
    result = extract_targets('add_test_result(target="calculator.py:add", status="PASS", functional_test_feedback=None)')
    assert [target.identifier for target in result.targets] == ["calculator.py:add"]


def test_unresolved_dynamic_target_is_reported_not_guessed():
    result = extract_targets('target = get_target_name()\nai_not_needed(target)')
    assert result.targets == ()
    assert result.unresolved == (2,)


def test_ambiguous_variable_is_not_resolved():
    source = '''
if passed:
    target = "calculator.py:add"
else:
    target = "calculator.py:subtract"
add_test_result(target, "FAIL", "details")
'''
    result = extract_targets(source)
    assert result.targets == ()
    assert result.unresolved == (6,)


def test_duplicate_target_calls_create_one_extracted_target():
    source = '''
ai_not_needed("calculator.py:add")
add_test_result("calculator.py:add", "PASS", None)
'''
    result = extract_targets(source)
    assert len(result.targets) == 1
    assert result.targets[0].identifier == "calculator.py:add"


def test_ignores_unrelated_calls():
    result = extract_targets('print("hello")\nclient.submit_feedback("not a target")')
    assert result.targets == ()
    assert result.unresolved == ()


def test_syntax_error_is_reported():
    result = extract_targets('def broken(:')
    assert result.errors and not result.targets


def test_resolves_reassigned_variable_at_each_call_site():
    source = '''
target = "calculator.py:add"
ai_not_needed(target)
target = "calculator.py:subtract"
add_test_result(target, "PASS", None)
'''
    result = extract_targets(source)
    assert [target.identifier for target in result.targets] == [
        "calculator.py:add",
        "calculator.py:subtract",
    ]
    assert result.unresolved == ()


def test_resolves_aliases_using_the_value_at_assignment_time():
    source = '''
TARGET = "calculator.py:add"
first = TARGET
TARGET = "calculator.py:subtract"
second = TARGET
ai_not_needed(first)
add_test_result(second, "PASS", None)
'''
    result = extract_targets(source)
    assert [target.identifier for target in result.targets] == [
        "calculator.py:add",
        "calculator.py:subtract",
    ]
    assert result.unresolved == ()


def test_does_not_resolve_function_parameter_without_call_site_analysis():
    source = '''
def report(target):
    add_test_result(target, "PASS", None)
'''
    result = extract_targets(source)
    assert result.targets == ()
    assert result.unresolved == (3,)


def test_does_not_resolve_dynamically_constructed_target():
    source = '''
name = "add"
target = "calculator.py:" + name
ai_not_needed(target)
'''
    result = extract_targets(source)
    assert result.targets == ()
    assert result.unresolved == (4,)


def test_resolves_target_inside_a_branch_but_not_after_ambiguous_merge():
    source = '''
if passed:
    target = "calculator.py:add"
    ai_not_needed(target)
else:
    target = "calculator.py:subtract"
    ai_not_needed(target)
add_test_result(target, "PASS", None)
'''
    result = extract_targets(source)
    assert [target.identifier for target in result.targets] == [
        "calculator.py:add",
        "calculator.py:subtract",
    ]
    assert result.unresolved == (8,)


def test_infers_method_class_and_file_kinds():
    result = extract_targets('''
ai_not_needed("subtract")
ai_not_needed("Calculator")
ai_not_needed("calculator.py")
''')
    assert [target.inferred_kind for target in result.targets] == ["METHOD", "CLASS", "FILE"]


def test_resolves_module_constants_inside_nested_functions():
    source = '''
TARGET = "calculator.py:add"

def report():
    def nested_report():
        add_test_result(TARGET, "PASS", None)

    nested_report()
'''
    result = extract_targets(source)

    assert [target.identifier for target in result.targets] == [
        "calculator.py:add"
    ]
    assert result.unresolved == ()


def test_reporting_calls_inside_try_block_are_unresolved():
    source = '''
try:
    add_test_result("calculator.py:add", "PASS", None)
except Exception:
    pass
'''
    result = extract_targets(source)

    assert result.targets == ()
    assert result.unresolved == (3,)


def test_reporting_calls_inside_loop_are_extracted():
    source = '''
for test in tests:
    add_test_result("calculator.py:add", "PASS", None)
'''
    result = extract_targets(source)

    assert [target.identifier for target in result.targets] == [
        "calculator.py:add"
    ]
    assert result.unresolved == ()


def test_empty_target_identifier_is_unresolved():
    result = extract_targets('ai_not_needed("")')

    assert result.targets == ()
    assert result.unresolved == (1,)


def test_whitespace_only_target_identifier_is_unresolved():
    result = extract_targets('add_test_result("   ", "PASS", None)')

    assert result.targets == ()
    assert result.unresolved == (1,)


def test_extracts_multiple_distinct_calls_on_same_line():
    source = '''
ai_not_needed("calculator.py:add"); add_test_result("calculator.py:subtract", "PASS", None)
'''
    result = extract_targets(source)

    assert [target.identifier for target in result.targets] == [
        "calculator.py:add",
        "calculator.py:subtract",
    ]


def test_does_not_execute_uploaded_python_source(tmp_path):
    marker = tmp_path / "should_not_exist.txt"

    source = f'''
from pathlib import Path

Path({str(marker)!r}).write_text("executed")
ai_not_needed("calculator.py:add")
'''

    result = extract_targets(source)

    assert [target.identifier for target in result.targets] == [
        "calculator.py:add"
    ]
    assert not marker.exists()


def test_non_string_source_returns_error():
    result = extract_targets(None)

    assert result.targets == ()
    assert result.unresolved == ()
    assert result.errors

