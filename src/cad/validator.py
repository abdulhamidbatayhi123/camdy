"""Script validation and safety checks.

Performs AST-based analysis of generated Python scripts to ensure
they are safe to execute and likely to produce valid CadQuery output.
"""

from __future__ import annotations
import ast
import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)

# Modules that are absolutely forbidden
BLOCKED_MODULES = {
    "os", "sys", "subprocess", "shutil", "pathlib",
    "socket", "http", "urllib", "requests",
    "importlib", "ctypes", "signal",
    "multiprocessing", "threading",
    "pickle", "shelve",
    "__builtin__", "builtins",
}

# Allowed modules for CadQuery scripts
ALLOWED_MODULES = {
    "cadquery", "cq",
    "math", "numpy", "np",
    "typing",
}


@dataclass
class ValidationResult:
    """Result of a script validation check."""
    is_valid: bool
    errors: list[str]
    warnings: list[str]
    has_result_assignment: bool


def validate_script(script: str) -> ValidationResult:
    """Validate a CadQuery script for safety and correctness.
    
    Performs:
    1. Syntax check (can it be parsed?)
    2. Import safety check (no dangerous modules)
    3. Dangerous function check (no eval, exec, etc.)
    4. Result assignment check (must assign to 'result')
    
    Args:
        script: Python script string to validate
        
    Returns:
        ValidationResult with errors and warnings
    """
    errors: list[str] = []
    warnings: list[str] = []
    has_result = False
    
    # 1. Syntax check
    try:
        tree = ast.parse(script)
    except SyntaxError as e:
        return ValidationResult(
            is_valid=False,
            errors=[f"Syntax error: {e}"],
            warnings=[],
            has_result_assignment=False,
        )
    
    # 2. Walk the AST and check for issues
    for node in ast.walk(tree):
        # Check imports
        if isinstance(node, ast.Import):
            for alias in node.names:
                module_root = alias.name.split(".")[0]
                if module_root in BLOCKED_MODULES:
                    errors.append(f"Blocked import: '{alias.name}' is not allowed")
                elif module_root not in ALLOWED_MODULES:
                    warnings.append(f"Unusual import: '{alias.name}' — verify this is needed")
        
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                module_root = node.module.split(".")[0]
                if module_root in BLOCKED_MODULES:
                    errors.append(f"Blocked import: 'from {node.module}' is not allowed")
                elif module_root not in ALLOWED_MODULES:
                    warnings.append(f"Unusual import: 'from {node.module}' — verify this is needed")
        
        # Check for dangerous builtins
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                if node.func.id in ("eval", "exec", "compile", "__import__", "open"):
                    errors.append(f"Dangerous function call: '{node.func.id}()' is not allowed")
        
        # Check for result assignment
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "result":
                    has_result = True
    
    if not has_result:
        errors.append(
            "No 'result' variable assignment found. "
            "The script must assign the final CadQuery object to 'result'."
        )
    
    # 3. Check for cadquery import
    has_cq_import = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "cadquery" or (alias.asname and alias.asname == "cq"):
                    has_cq_import = True
        elif isinstance(node, ast.ImportFrom):
            if node.module and node.module.startswith("cadquery"):
                has_cq_import = True
    
    if not has_cq_import:
        warnings.append("No 'import cadquery' found — CadQuery must be imported")
    
    return ValidationResult(
        is_valid=len(errors) == 0,
        errors=errors,
        warnings=warnings,
        has_result_assignment=has_result,
    )
