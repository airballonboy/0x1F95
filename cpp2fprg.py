#!/usr/bin/env python3
"""
cpp2fprg.py - Convert a C++ source file (.cpp) into a Flowgorithm flowchart (.fprg).

Architecture:
  1. Diagnostics & Identifier Sanitizer: Enforces Flowgorithm's case-insensitive,
     underscore-free alphanumeric naming rules ([A-Za-z][A-Za-z0-9]*) and collects
     line-numbered warnings for unsupported C++ constructs.
  2. Flowgorithm IR: Typed dataclasses modeling Flowgorithm functions, parameters,
     and structured flowchart shapes.
  3. C++ Parser & AST Extractor (tree-sitter-cpp): Parses C++ into a concrete syntax
     tree and extracts classes, single inheritance, constructors, methods, free
     functions, types, and unsupported-feature warnings.
  4. AST-to-Flowgorithm Mapper: Lowers expressions, cin/cout/getline, control flow
     (if/else, while, do-while, for, range-based for, std::for_each/for_each_n,
     switch->if/else, boolean-guarded break/continue/return), std::vector<T>
     (backing array + logical size + capacity helpers), std::map<K, V> /
     std::unordered_map<K, V> (parallel key/value arrays + logical size + helpers),
     and classes (parallel field arrays + 1-element counter array indexed by Object ID).
  5. XML Writer & Pre-Save Validator: Serializes .fprg XML and validates well-formedness,
     schema structure, identifier legality, declarations, and return bindings.

Usage:
  python cpp2fprg.py input.cpp -o output.fprg
"""

import argparse
import base64
import datetime
import re
import socket
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


# ==============================================================================
# 1. FLOWGORITHM SPECIFICATION CONSTANTS & DIAGNOSTICS
# ==============================================================================

FLOWGORITHM_TYPES: Set[str] = {"Integer", "Real", "String", "Boolean"}
FLOWGORITHM_RETURN_TYPES: Set[str] = {"None", "Integer", "Real", "String", "Boolean"}

# Official Flowgorithm reserved words, data types, and intrinsic functions.
# Flowgorithm identifiers are case-insensitive and prohibit underscores ('_').
FLOWGORITHM_RESERVED: Set[str] = {
    "and", "false", "mod", "not", "or", "pi", "true",
    "boolean", "integer", "real", "string", "none",
    "abs", "arccos", "arcsin", "arctan", "arccosh", "arcsinh", "arctanh",
    "char", "cos", "cosh", "eof", "int", "len", "ln", "log", "log10",
    "random", "sgn", "sin", "sinh", "size", "sqrt", "tan", "tanh",
    "tochar", "tocode", "tofixed", "tointeger", "toreal", "tostring",
    "main",
}

UNSUPPORTED_STL_CONTAINERS: Set[str] = {
    "multimap", "unordered_multimap",
    "set", "unordered_set", "multiset", "unordered_multiset",
    "list", "forward_list", "deque", "queue", "priority_queue",
    "stack", "array", "pair", "tuple", "span", "optional", "variant",
    "bitset",
    "shared_ptr", "unique_ptr", "weak_ptr", "function", "thread",
    "mutex", "atomic", "regex", "stringstream", "istringstream",
    "ostringstream", "ifstream", "ofstream", "fstream",
}

UNSUPPORTED_STREAM_MANIPULATORS: Set[str] = {
    "setw", "setprecision", "fixed", "hex", "oct", "dec",
    "boolalpha", "noboolalpha", "left", "right", "internal",
    "setfill", "scientific", "showpoint", "noshowpoint", "showpos",
    "noshowpos", "uppercase", "nouppercase", "showbase", "noshowbase",
}

VALID_FPRG_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]*$")


@dataclass
class Diagnostic:
    """Line-numbered diagnostic (ERROR or WARNING) for C++ constructs."""
    line: int
    column: int
    message: str
    severity: str = "WARNING"

    def format(self) -> str:
        if self.line > 0:
            return f"[{self.severity} {self.line}:{self.column}] {self.message}"
        return f"[{self.severity}] {self.message}"


DiagnosticWarning = Diagnostic


class UnsupportedFeatureError(Exception):
    """Raised when conversion encounters unsupported C++ features in strict mode."""

    def __init__(self, errors: List[Diagnostic], warnings: Optional[List[Diagnostic]] = None) -> None:
        self.errors = list(errors)
        self.warnings = list(warnings or [])
        super().__init__("\n".join(err.format() for err in self.errors))


class DiagnosticCollector:
    """Collects deduplicated errors and warnings during C++ AST extraction and lowering."""

    def __init__(self) -> None:
        self.diagnostics: List[Diagnostic] = []
        self._seen: Set[Tuple[str, int, int, str]] = set()

    def _add(self, severity: str, message: str, node: Any = None) -> None:
        line, col = 0, 0
        if node is not None and hasattr(node, "start_point"):
            line = int(node.start_point[0]) + 1
            col = int(node.start_point[1]) + 1
        key = (severity, line, col, message)
        if key not in self._seen:
            self._seen.add(key)
            self.diagnostics.append(Diagnostic(line, col, message, severity=severity))

    def warn(self, message: str, node: Any = None) -> None:
        self._add("WARNING", message, node)

    def error(self, message: str, node: Any = None) -> None:
        self._add("ERROR", message, node)

    @property
    def warnings(self) -> List[Diagnostic]:
        return [d for d in self.diagnostics if d.severity == "WARNING"]

    @property
    def errors(self) -> List[Diagnostic]:
        return [d for d in self.diagnostics if d.severity == "ERROR"]


WarningCollector = DiagnosticCollector


# ==============================================================================
# 2. IDENTIFIER SANITIZATION & STRING ESCAPING
# ==============================================================================

def node_text(node: Any) -> str:
    """Extract UTF-8 text from a tree-sitter Node."""
    if node is None:
        return ""
    raw = getattr(node, "text", b"")
    if isinstance(raw, (bytes, bytearray)):
        return raw.decode("utf-8", errors="replace")
    return str(raw)


def to_camel_identifier(raw: str, prefix_if_digit: str = "v", fallback: str = "ident") -> str:
    """Convert a C++ identifier into strict Flowgorithm camelCase (no underscores)."""
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", raw).strip("_")
    if not cleaned:
        cleaned = fallback
    parts = [p for p in cleaned.split("_") if p]
    if not parts:
        return fallback
    first = parts[0]
    rest = [p[0].upper() + p[1:] if len(p) > 1 else p.upper() for p in parts[1:]]
    candidate = first + "".join(rest)
    if not candidate[0].isalpha():
        candidate = prefix_if_digit + candidate
    return candidate


class IdentifierScope:
    """Allocates case-insensitively unique Flowgorithm identifiers."""

    def __init__(self, forbidden_lower: Optional[Set[str]] = None) -> None:
        self.used_lower: Set[str] = set(FLOWGORITHM_RESERVED)
        if forbidden_lower:
            self.used_lower.update(s.lower() for s in forbidden_lower)

    def allocate(self, raw_name: str, reserved_suffix: str = "Var") -> str:
        base = to_camel_identifier(raw_name)
        if base.lower() in FLOWGORITHM_RESERVED:
            base = base + reserved_suffix
        candidate = base
        idx = 2
        while candidate.lower() in self.used_lower:
            candidate = f"{base}{idx}"
            idx += 1
        self.used_lower.add(candidate.lower())
        return candidate


def decode_cpp_escapes(raw_inner: str) -> str:
    """Decode C++ character/string backslash escapes."""
    out: List[str] = []
    i, n = 0, len(raw_inner)
    esc_map = {
        "n": "\n", "t": "\t", "r": "\r", "\\": "\\",
        '"': '"', "'": "'", "0": "\0", "a": "\a", "b": "\b", "f": "\f", "v": "\v",
    }
    while i < n:
        if raw_inner[i] == "\\" and i + 1 < n:
            nxt = raw_inner[i + 1]
            if nxt in esc_map:
                out.append(esc_map[nxt])
                i += 2
                continue
            if nxt == "x" and i + 3 < n:
                try:
                    out.append(chr(int(raw_inner[i + 2 : i + 4], 16)))
                    i += 4
                    continue
                except ValueError:
                    pass
        out.append(raw_inner[i])
        i += 1
    return "".join(out)


def python_str_to_flowgorithm_expr(text: str) -> str:
    """
    Convert a Python string into a valid Flowgorithm string expression.
    Flowgorithm has no backslash escape sequences inside quotes; double quotes
    and control characters are emitted via ToChar(code) concatenated with '&'.
    """
    if not text:
        return '""'
    parts: List[str] = []
    buf: List[str] = []
    for ch in text:
        code = ord(ch)
        if ch == '"':
            if buf:
                parts.append('"' + "".join(buf) + '"')
                buf = []
            parts.append("ToChar(34)")
        elif ch == "\n":
            if buf:
                parts.append('"' + "".join(buf) + '"')
                buf = []
            parts.append("ToChar(13) & ToChar(10)")
        elif ch == "\r":
            continue
        elif ch == "\t":
            if buf:
                parts.append('"' + "".join(buf) + '"')
                buf = []
            parts.append("ToChar(9)")
        elif code < 32:
            if buf:
                parts.append('"' + "".join(buf) + '"')
                buf = []
            parts.append(f"ToChar({code})")
        else:
            buf.append(ch)
    if buf:
        parts.append('"' + "".join(buf) + '"')
    return " & ".join(parts) if parts else '""'


# ==============================================================================
# 3. FLOWGORITHM INTERMEDIATE REPRESENTATION (IR)
# ==============================================================================

class FprgStmt:
    """Base class for Flowgorithm statement shapes."""


@dataclass
class FprgDeclare(FprgStmt):
    name: str
    var_type: str
    is_array: bool = False
    size: str = ""


@dataclass
class FprgAssign(FprgStmt):
    variable: str
    expression: str


@dataclass
class FprgInput(FprgStmt):
    variable: str


@dataclass
class FprgOutput(FprgStmt):
    expression: str
    newline: bool = True


@dataclass
class FprgCall(FprgStmt):
    expression: str


@dataclass
class FprgIf(FprgStmt):
    expression: str
    then_branch: List[FprgStmt] = field(default_factory=list)
    else_branch: List[FprgStmt] = field(default_factory=list)


@dataclass
class FprgWhile(FprgStmt):
    expression: str
    body: List[FprgStmt] = field(default_factory=list)


@dataclass
class FprgDo(FprgStmt):
    expression: str
    body: List[FprgStmt] = field(default_factory=list)


@dataclass
class FprgFor(FprgStmt):
    variable: str
    start: str
    end: str
    direction: str = "inc"
    step: str = "1"
    body: List[FprgStmt] = field(default_factory=list)


@dataclass
class FprgComment(FprgStmt):
    text: str


@dataclass
class FprgParam:
    name: str
    param_type: str
    is_array: bool = False


@dataclass
class FprgFunction:
    name: str
    return_type: str = "None"
    return_variable: str = ""
    parameters: List[FprgParam] = field(default_factory=list)
    body: List[FprgStmt] = field(default_factory=list)


@dataclass
class FprgProgram:
    name: str
    authors: str = "cpp2fprg"
    about: str = "Converted from C++ source by cpp2fprg.py"
    fileversion: str = "4.2"
    functions: List[FprgFunction] = field(default_factory=list)


# ==============================================================================
# 4. C++ PARSER & SEMANTIC AST EXTRACTOR (tree-sitter-cpp)
# ==============================================================================

def parse_cpp_with_treesitter(source_bytes: bytes) -> Any:
    """Parse C++ source bytes using tree-sitter and tree-sitter-cpp."""
    try:
        from tree_sitter import Language, Parser
        import tree_sitter_cpp
    except ImportError as exc:
        raise RuntimeError(
            "Missing parser dependencies 'tree-sitter' and 'tree-sitter-cpp'.\n"
            "Install with: pip install tree-sitter tree-sitter-cpp"
        ) from exc

    cpp_lang = Language(tree_sitter_cpp.language())
    try:
        parser = Parser(cpp_lang)
    except TypeError:
        # Compatibility fallback for older py-tree-sitter APIs
        parser = Parser()
        if hasattr(parser, "language"):
            parser.language = cpp_lang
        else:
            parser.set_language(cpp_lang)  # type: ignore[attr-defined]

    return parser.parse(source_bytes)


@dataclass
class CppTypeSpec:
    kind: str  # "scalar" | "array" | "vector" | "map" | "pair" | "map_iter" | "class" | "void" | "auto"
    flow_type: str  # "Integer" | "Real" | "String" | "Boolean" | "None"
    elem_type: Optional["CppTypeSpec"] = None
    key_type: Optional["CppTypeSpec"] = None
    val_type: Optional["CppTypeSpec"] = None
    is_ordered_map: bool = True
    iter_target: Optional[str] = None
    class_name: Optional[str] = None
    array_size_node: Any = None
    is_ref: bool = False
    is_const: bool = False

    def default_literal(self) -> str:
        return {
            "Integer": "0",
            "Real": "0.0",
            "String": '""',
            "Boolean": "false",
        }.get(self.flow_type, "0")


@dataclass
class CppParamDef:
    name: str
    type_spec: CppTypeSpec
    default_node: Any = None


@dataclass
class CppFieldDef:
    name: str
    type_spec: CppTypeSpec
    access: str = "private"
    is_static: bool = False
    default_node: Any = None
    origin_class: str = ""


@dataclass
class CppFuncDef:
    cpp_name: str
    return_type: CppTypeSpec
    params: List[CppParamDef]
    body_node: Any
    is_constructor: bool = False
    is_destructor: bool = False
    is_method: bool = False
    is_static: bool = False
    owner_class: Optional[str] = None
    access: str = "public"
    init_list_node: Any = None
    flow_name: str = ""
    needed_classes: List[str] = field(default_factory=list)


@dataclass
class CppClassDef:
    name: str
    is_struct: bool = False
    base_classes: List[str] = field(default_factory=list)
    fields: List[CppFieldDef] = field(default_factory=list)
    constructors: List[CppFuncDef] = field(default_factory=list)
    methods: List[CppFuncDef] = field(default_factory=list)
    count_array_name: str = ""
    field_array_names: Dict[str, str] = field(default_factory=dict)
    static_array_names: Dict[str, str] = field(default_factory=dict)

    def get_field(self, fname: str) -> Optional[CppFieldDef]:
        return next((f for f in self.fields if f.name == fname), None)

    def store_params(self) -> List[FprgParam]:
        params = [FprgParam(name=self.count_array_name, param_type="Integer", is_array=True)]
        for f in self.fields:
            arr_nm = self.static_array_names[f.name] if f.is_static else self.field_array_names[f.name]
            params.append(FprgParam(name=arr_nm, param_type=f.type_spec.flow_type, is_array=True))
        return params

    def store_arg_names(self) -> List[str]:
        return [p.name for p in self.store_params()]


@dataclass
class ExtractedCppUnit:
    macros: Dict[str, str] = field(default_factory=dict)
    global_consts: List[Tuple[str, CppTypeSpec, Any]] = field(default_factory=list)
    classes: Dict[str, CppClassDef] = field(default_factory=dict)
    class_order: List[str] = field(default_factory=list)
    free_functions: List[CppFuncDef] = field(default_factory=list)
    main_func: Optional[CppFuncDef] = None
    top_comments: List[str] = field(default_factory=list)


class CppAstExtractor:
    """Extracts semantic definitions and unsupported-feature warnings from tree-sitter-cpp AST."""

    def __init__(self, warnings: WarningCollector) -> None:
        self.warnings = warnings
        self.known_classes: Set[str] = set()
        self.unit = ExtractedCppUnit()

    def extract(self, root: Any) -> ExtractedCppUnit:
        if getattr(root, "has_error", False):
            reported = False

            def find_syntax_errors(n: Any) -> None:
                nonlocal reported
                nt = getattr(n, "type", "")
                if nt == "ERROR" or getattr(n, "is_missing", False):
                    reported = True
                    self.warnings.error(
                        f"Syntax error detected near '{node_text(n)[:40].strip()}'.",
                        n,
                    )
                    return
                for ch in getattr(n, "children", []):
                    find_syntax_errors(ch)

            find_syntax_errors(root)
            if not reported:
                self.warnings.error(
                    "Syntax error(s) detected in input C++ file by tree-sitter-cpp.",
                    root,
                )
        self._discover_classes(root)
        self._extract_top_level(root)
        self._resolve_inheritance()
        return self.unit

    def _discover_classes(self, node: Any) -> None:
        for ch in node.named_children:
            t = ch.type
            if t in ("class_specifier", "struct_specifier"):
                nm = ch.child_by_field_name("name")
                if nm is not None and ch.child_by_field_name("body") is not None:
                    self.known_classes.add(self._strip_ns(node_text(nm)))
            elif t == "declaration":
                tp = ch.child_by_field_name("type")
                if tp is not None and tp.type in ("class_specifier", "struct_specifier"):
                    nm = tp.child_by_field_name("name")
                    if nm is not None and tp.child_by_field_name("body") is not None:
                        self.known_classes.add(self._strip_ns(node_text(nm)))
            elif t == "namespace_definition":
                body = ch.child_by_field_name("body")
                if body is not None:
                    self._discover_classes(body)

    def _extract_top_level(self, node: Any) -> None:
        for ch in node.named_children:
            t = ch.type
            if t in ("preproc_include", "using_declaration", "alias_declaration", "type_definition", "empty_declaration"):
                continue
            elif t == "comment":
                cleaned = self._clean_comment(node_text(ch))
                if cleaned:
                    self.unit.top_comments.append(cleaned)
            elif t == "preproc_def":
                nm = ch.child_by_field_name("name")
                val = ch.child_by_field_name("value")
                if nm is not None and val is not None:
                    vtxt = node_text(val).strip()
                    if vtxt:
                        self.unit.macros[node_text(nm).strip()] = vtxt
            elif t == "preproc_function_def":
                nm = ch.child_by_field_name("name")
                self.warnings.error(f"Function-like preprocessor macro '{node_text(nm)}' is not supported yet.", ch)
            elif t == "template_declaration":
                self.warnings.error(
                    "C++ templates ('template<...>') are not supported yet in Flowgorithm.",
                    ch,
                )
            elif t == "union_specifier":
                self.warnings.error("C++ 'union' types are not supported yet in Flowgorithm.", ch)
            elif t == "enum_specifier":
                self.warnings.error("C++ 'enum' types are not supported yet in Flowgorithm.", ch)
            elif t == "linkage_specification":
                self.warnings.error("C++ linkage specification (e.g. extern \"C\") is not supported yet.", ch)
            elif t == "concept_definition":
                self.warnings.error("C++ concepts are not supported yet in Flowgorithm.", ch)
            elif t == "friend_declaration":
                self.warnings.error("C++ 'friend' declarations are not supported yet in Flowgorithm.", ch)
            elif t == "static_assert_declaration":
                self.warnings.error("C++ 'static_assert' is not supported yet in Flowgorithm.", ch)
            elif t in ("class_specifier", "struct_specifier"):
                self._extract_class(ch)
            elif t == "function_definition":
                self._extract_function_def(ch, owner_class=None, access="public")
            elif t == "declaration":
                tp = ch.child_by_field_name("type")
                if tp is not None and tp.type in ("class_specifier", "struct_specifier") and tp.child_by_field_name("body") is not None:
                    self._extract_class(tp)
                    extra = [
                        c for c in ch.named_children
                        if c != tp and c.type not in ("type_qualifier", "storage_class_specifier")
                    ]
                    if extra:
                        self._extract_top_declaration(ch)
                else:
                    self._extract_top_declaration(ch)
            elif t == "namespace_definition":
                body = ch.child_by_field_name("body")
                if body is not None:
                    self._extract_top_level(body)
            elif t in ("preproc_ifdef", "preproc_if", "preproc_elif", "preproc_else"):
                cond_node = ch.child_by_field_name("condition")
                name_node = ch.child_by_field_name("name")
                for sub in ch.named_children:
                    if sub in (cond_node, name_node) or sub.type in ("preproc_arg", "identifier", "binary_expression", "unary_expression", "number_literal", "parenthesized_expression", "preproc_defined"):
                        continue
                    self._extract_top_level_single(sub)
            elif t == "preproc_call":
                continue
            elif t == "ERROR":
                continue
            else:
                self.warnings.error(f"Unsupported top-level C++ construct '{t}'.", ch)

    def _extract_top_level_single(self, ch: Any) -> None:
        t = ch.type
        if t in ("preproc_include", "using_declaration", "alias_declaration", "type_definition", "empty_declaration", "preproc_call", "ERROR"):
            return
        if t == "comment":
            cleaned = self._clean_comment(node_text(ch))
            if cleaned:
                self.unit.top_comments.append(cleaned)
        elif t == "preproc_def":
            nm = ch.child_by_field_name("name")
            val = ch.child_by_field_name("value")
            if nm is not None and val is not None:
                vtxt = node_text(val).strip()
                if vtxt:
                    self.unit.macros[node_text(nm).strip()] = vtxt
        elif t == "preproc_function_def":
            nm = ch.child_by_field_name("name")
            self.warnings.error(f"Function-like preprocessor macro '{node_text(nm)}' is not supported yet.", ch)
        elif t == "template_declaration":
            self.warnings.error("C++ templates ('template<...>') are not supported yet in Flowgorithm.", ch)
        elif t == "union_specifier":
            self.warnings.error("C++ 'union' types are not supported yet in Flowgorithm.", ch)
        elif t == "enum_specifier":
            self.warnings.error("C++ 'enum' types are not supported yet in Flowgorithm.", ch)
        elif t in ("linkage_specification", "concept_definition", "friend_declaration", "static_assert_declaration"):
            self.warnings.error(f"Unsupported top-level C++ construct '{t}'.", ch)
        elif t in ("class_specifier", "struct_specifier"):
            self._extract_class(ch)
        elif t == "function_definition":
            self._extract_function_def(ch, owner_class=None, access="public")
        elif t == "declaration":
            tp = ch.child_by_field_name("type")
            if tp is not None and tp.type in ("class_specifier", "struct_specifier") and tp.child_by_field_name("body") is not None:
                self._extract_class(tp)
                extra = [
                    c for c in ch.named_children
                    if c != tp and c.type not in ("type_qualifier", "storage_class_specifier")
                ]
                if extra:
                    self._extract_top_declaration(ch)
            else:
                self._extract_top_declaration(ch)
        elif t == "namespace_definition":
            body = ch.child_by_field_name("body")
            if body is not None:
                self._extract_top_level(body)
        elif t in ("preproc_ifdef", "preproc_if", "preproc_elif", "preproc_else"):
            cond_node = ch.child_by_field_name("condition")
            name_node = ch.child_by_field_name("name")
            for sub in ch.named_children:
                if sub in (cond_node, name_node) or sub.type in ("preproc_arg", "identifier", "binary_expression", "unary_expression", "number_literal", "parenthesized_expression", "preproc_defined"):
                    continue
                self._extract_top_level_single(sub)
        else:
            self.warnings.error(f"Unsupported top-level C++ construct '{t}'.", ch)

    def _extract_top_declaration(self, decl_node: Any) -> None:
        raw_txt = node_text(decl_node)
        is_const = (
            any(c.type == "type_qualifier" and "const" in node_text(c) for c in decl_node.named_children)
            or "constexpr" in raw_txt.split("=", 1)[0]
        )
        type_node = decl_node.child_by_field_name("type")
        for ch in decl_node.named_children:
            if ch == type_node or ch.type in (
                "type_qualifier", "storage_class_specifier", "primitive_type",
                "type_identifier", "sized_type_specifier", "qualified_identifier", "template_type"
            ):
                continue
            if ch.type == "function_declarator":
                continue
            decl_target = ch.child_by_field_name("declarator") if ch.type == "init_declarator" else ch
            val_node = ch.child_by_field_name("value") if ch.type == "init_declarator" else None
            if decl_target is not None and self._contains_type(decl_target, "function_declarator"):
                continue

            qname = self._extract_declarator_name(decl_target)
            if "::" in qname:
                cls_name, fld_name = qname.split("::", 1)
                if cls_name in self.unit.classes:
                    fld = self.unit.classes[cls_name].get_field(fld_name)
                    if fld is not None and fld.is_static and val_node is not None:
                        fld.default_node = val_node
                        continue

            tspec = self.extract_type(type_node, decl_target, is_const=is_const)
            if is_const and tspec.kind == "scalar" and val_node is not None:
                self.unit.global_consts.append((qname, tspec, val_node))
            else:
                self.warnings.error(
                    f"Mutable global variable '{qname}' is not supported yet (Flowgorithm has no global variables).",
                    decl_node,
                )
                if tspec.kind == "scalar" and val_node is not None:
                    self.unit.global_consts.append((qname, tspec, val_node))

    def _extract_class(self, cls_node: Any) -> None:
        nm_node = cls_node.child_by_field_name("name")
        body_node = cls_node.child_by_field_name("body")
        if nm_node is None or body_node is None:
            return
        cname = self._strip_ns(node_text(nm_node))
        is_struct = (cls_node.type == "struct_specifier")
        cdef = self.unit.classes.get(cname) or CppClassDef(name=cname, is_struct=is_struct)
        current_access = "public" if is_struct else "private"

        for ch in cls_node.named_children:
            if ch.type == "base_class_clause":
                for bch in ch.named_children:
                    if bch.type in ("type_identifier", "qualified_identifier"):
                        bname = self._strip_ns(node_text(bch))
                        if bname not in cdef.base_classes:
                            cdef.base_classes.append(bname)
                    elif bch.type == "template_type":
                        self.warnings.error(f"Template base class '{node_text(bch)}' is not supported yet.", bch)
                if len(cdef.base_classes) > 1:
                    self.warnings.error(
                        f"Multiple inheritance on '{cname}' ({', '.join(cdef.base_classes)}) is not supported yet (single inheritance only).",
                        ch,
                    )

        for item in body_node.named_children:
            it = item.type
            if it == "access_specifier":
                spec = node_text(item).replace(":", "").strip().lower()
                if spec in ("public", "private", "protected"):
                    current_access = spec
            elif it == "comment":
                continue
            elif it == "template_declaration":
                self.warnings.error(f"Template member in class '{cname}' is not supported yet.", item)
            elif it in ("class_specifier", "struct_specifier", "enum_specifier", "union_specifier", "friend_declaration", "static_assert_declaration"):
                self.warnings.error(f"Unsupported member construct '{it}' in class '{cname}'.", item)
            elif it == "function_definition":
                self._extract_function_def(item, owner_class=cname, access=current_access, target_cdef=cdef)
            elif it == "field_declaration":
                self._extract_field_decl(item, cdef, current_access)
            elif it in ("alias_declaration", "type_definition", "using_declaration", "empty_declaration"):
                continue
            else:
                self.warnings.error(f"Unsupported member construct '{it}' in class '{cname}'.", item)

        if cname not in self.unit.classes:
            self.unit.classes[cname] = cdef
            self.unit.class_order.append(cname)

    def _extract_field_decl(self, fnode: Any, cdef: CppClassDef, access: str) -> None:
        if self._contains_type(fnode, "operator_name") or self._contains_type(fnode, "operator_cast"):
            self.warnings.error(f"Operator overloading in class '{cdef.name}' is not supported yet in Flowgorithm.", fnode)
            return
        if self._contains_type(fnode, "function_declarator"):
            ftxt = node_text(fnode)
            if "virtual" in ftxt and re.search(r"=\s*0\s*;", ftxt):
                self.warnings.error(
                    f"Pure virtual method in '{cdef.name}' is not supported yet in Flowgorithm.",
                    fnode,
                )
            elif "virtual" in ftxt:
                self.warnings.warn(
                    f"Virtual method declaration in '{cdef.name}' is not dynamically dispatched in Flowgorithm.",
                    fnode,
                )
            return

        is_static = any(
            c.type == "storage_class_specifier" and node_text(c).strip() == "static"
            for c in fnode.named_children
        )
        is_const = any(c.type == "type_qualifier" and "const" in node_text(c) for c in fnode.named_children)
        type_node = fnode.child_by_field_name("type")
        default_val = fnode.child_by_field_name("default_value")

        declarators = [
            c for c in fnode.named_children
            if c != type_node and c != default_val and c.type not in (
                "storage_class_specifier", "type_qualifier", "primitive_type",
                "type_identifier", "sized_type_specifier", "qualified_identifier", "template_type"
            )
        ]
        for d in declarators:
            d_target = d.child_by_field_name("declarator") if d.type == "init_declarator" else d
            d_val = (d.child_by_field_name("value") if d.type == "init_declarator" else None) or default_val
            fname = self._extract_declarator_name(d_target)
            if not fname:
                continue
            tspec = self.extract_type(type_node, d_target, is_const=is_const)
            if tspec.kind in ("vector", "array", "map"):
                self.warnings.error(
                    f"Field '{cdef.name}::{fname}' is a {tspec.kind}: Flowgorithm supports only 1D arrays, so per-object container fields cannot be nested inside parallel arrays.",
                    fnode,
                )
                continue
            cdef.fields.append(CppFieldDef(
                name=fname,
                type_spec=tspec,
                access=access,
                is_static=is_static,
                default_node=d_val,
                origin_class=cdef.name,
            ))

    def _extract_function_def(
        self,
        fn_node: Any,
        owner_class: Optional[str],
        access: str,
        target_cdef: Optional[CppClassDef] = None,
    ) -> None:
        if self._contains_type(fn_node, "operator_name") or self._contains_type(fn_node, "operator_cast"):
            self.warnings.error(
                f"Operator overloading ('{node_text(fn_node).splitlines()[0].strip()}') is not supported yet in Flowgorithm.",
                fn_node,
            )
            return

        header_prefix = node_text(fn_node).split("{", 1)[0]
        if "virtual " in header_prefix:
            self.warnings.warn(
                f"Virtual method in '{owner_class or 'global'}': Flowgorithm has no vtable polymorphism; calls bind statically.",
                fn_node,
            )

        is_static = any(
            c.type == "storage_class_specifier" and node_text(c).strip() == "static"
            for c in fn_node.named_children
        )
        type_node = fn_node.child_by_field_name("type")
        decl_node = fn_node.child_by_field_name("declarator")
        body_node = fn_node.child_by_field_name("body")
        if decl_node is None or body_node is None:
            return

        fdecl = self._find_first_of_type(decl_node, "function_declarator")
        if fdecl is None:
            return
        name_node = fdecl.child_by_field_name("declarator")
        raw_name = node_text(name_node).strip()

        if "::" in raw_name and owner_class is None:
            prefix, member = raw_name.split("::", 1)
            prefix, member = prefix.strip(), member.strip()
            if prefix in self.unit.classes:
                owner_class = prefix
                target_cdef = self.unit.classes[prefix]
                raw_name = member

        if target_cdef is None and owner_class and owner_class in self.unit.classes:
            target_cdef = self.unit.classes[owner_class]

        if raw_name.startswith("~") or self._contains_type(name_node, "destructor_name"):
            self.warnings.warn(f"Destructor '{raw_name}' skipped (Flowgorithm parallel arrays do not invoke destructors).", fn_node)
            return

        is_ctor = (owner_class is not None and type_node is None and raw_name == owner_class)
        ret_spec = (
            CppTypeSpec(kind="class", flow_type="Integer", class_name=owner_class)
            if is_ctor
            else self.extract_type(type_node, decl_node)
        )
        init_list = next((c for c in fn_node.named_children if c.type == "field_initializer_list"), None)

        params: List[CppParamDef] = []
        plist = fdecl.child_by_field_name("parameters")
        if plist is not None:
            for p in plist.named_children:
                if p.type in ("parameter_declaration", "optional_parameter_declaration"):
                    p_const = any(c.type == "type_qualifier" and "const" in node_text(c) for c in p.named_children)
                    pt_node = p.child_by_field_name("type")
                    pd_node = p.child_by_field_name("declarator")
                    pdef_val = p.child_by_field_name("default_value")
                    if pt_node is not None and node_text(pt_node).strip() == "void" and pd_node is None:
                        continue
                    pname = self._extract_declarator_name(pd_node) if pd_node is not None else f"arg{len(params) + 1}"
                    ptspec = self.extract_type(pt_node, pd_node, is_const=p_const)
                    params.append(CppParamDef(name=pname or f"arg{len(params) + 1}", type_spec=ptspec, default_node=pdef_val))
                elif p.type == "variadic_parameter":
                    self.warnings.error(f"Variadic parameter ('...') in '{raw_name}' is not supported yet.", p)

        fdef = CppFuncDef(
            cpp_name=raw_name,
            return_type=ret_spec,
            params=params,
            body_node=body_node,
            is_constructor=is_ctor,
            is_method=(owner_class is not None and not is_ctor),
            is_static=is_static,
            owner_class=owner_class,
            access=access,
            init_list_node=init_list,
        )

        if is_ctor and target_cdef is not None:
            target_cdef.constructors.append(fdef)
        elif owner_class is not None and target_cdef is not None:
            target_cdef.methods.append(fdef)
        elif raw_name == "main":
            self.unit.main_func = fdef
        else:
            self.unit.free_functions.append(fdef)

    def _resolve_inheritance(self) -> None:
        visited: Set[str] = set()

        def flatten(cname: str) -> None:
            if cname in visited or cname not in self.unit.classes:
                return
            visited.add(cname)
            cdef = self.unit.classes[cname]
            if not cdef.base_classes:
                return
            base_name = cdef.base_classes[0]
            if base_name not in self.unit.classes:
                self.warnings.warn(f"Base class '{base_name}' of '{cname}' was not found in this source unit.")
                return
            flatten(base_name)
            bdef = self.unit.classes[base_name]

            own_fields = {f.name for f in cdef.fields}
            inherited_fields = [
                CppFieldDef(
                    name=bf.name,
                    type_spec=bf.type_spec,
                    access=bf.access,
                    is_static=False,
                    default_node=bf.default_node,
                    origin_class=bf.origin_class or base_name,
                )
                for bf in bdef.fields
                if not bf.is_static and bf.name not in own_fields
            ]
            cdef.fields = inherited_fields + cdef.fields

            own_methods = {(m.cpp_name, len(m.params)) for m in cdef.methods}
            for bm in bdef.methods:
                if not bm.is_static and (bm.cpp_name, len(bm.params)) not in own_methods:
                    cdef.methods.append(CppFuncDef(
                        cpp_name=bm.cpp_name,
                        return_type=bm.return_type,
                        params=list(bm.params),
                        body_node=bm.body_node,
                        is_method=True,
                        is_static=False,
                        owner_class=cname,
                        access=bm.access,
                    ))

        for cname in self.unit.class_order:
            flatten(cname)

    def extract_type(
        self,
        type_node: Any,
        declarator_node: Any = None,
        is_const: bool = False,
        allow_pair: bool = False,
    ) -> CppTypeSpec:
        is_ref = self._contains_type(declarator_node, "reference_declarator")
        has_ptr = (
            self._contains_type(declarator_node, "pointer_declarator")
            or self._contains_type(declarator_node, "abstract_pointer_declarator")
        )
        if type_node is None:
            return CppTypeSpec(kind="void", flow_type="None")

        raw_t = node_text(type_node).strip()
        if type_node.type in ("placeholder_type_specifier", "auto") or raw_t == "auto":
            return CppTypeSpec(kind="auto", flow_type="Integer", is_ref=is_ref, is_const=is_const)

        if has_ptr:
            ptr_count = node_text(declarator_node).count("*") if declarator_node is not None else 1
            if "char" in raw_t and ptr_count == 1:
                self.warnings.warn(
                    f"C-string pointer '{raw_t}*' mapped to Flowgorithm String (pointer arithmetic is unsupported).",
                    declarator_node or type_node,
                )
                return CppTypeSpec(kind="scalar", flow_type="String", is_const=is_const)
            self.warnings.error(
                f"Pointers ('{raw_t}{'*' * max(1, ptr_count)}') are not supported yet in Flowgorithm.",
                declarator_node or type_node,
            )

        base_spec = self._parse_base_type(type_node, is_ref=is_ref, is_const=is_const, allow_pair=allow_pair)
        arr_decl = self._find_first_of_type(declarator_node, "array_declarator")
        if arr_decl is not None:
            if self._find_first_of_type(arr_decl.child_by_field_name("declarator"), "array_declarator") is not None:
                self.warnings.error(
                    "Multi-dimensional arrays (e.g. a[M][N]) are not supported yet in Flowgorithm (1D arrays only).",
                    declarator_node,
                )
            sz_node = arr_decl.child_by_field_name("size")
            return CppTypeSpec(
                kind="array",
                flow_type=base_spec.flow_type,
                elem_type=base_spec,
                array_size_node=sz_node,
                is_ref=True,
                is_const=is_const,
            )
        return base_spec

    def _parse_base_type(
        self,
        tnode: Any,
        is_ref: bool = False,
        is_const: bool = False,
        allow_pair: bool = False,
    ) -> CppTypeSpec:
        tt = tnode.type
        txt = node_text(tnode).strip()
        if tt == "qualified_identifier":
            if (txt.endswith("::iterator") or txt.endswith("::const_iterator")) and ("map" in txt):
                return CppTypeSpec(
                    kind="map_iter",
                    flow_type="Integer",
                    is_ref=is_ref,
                    is_const=is_const or txt.endswith("::const_iterator"),
                )
            nm = tnode.child_by_field_name("name")
            if nm is not None and nm.type == "template_type":
                return self._parse_template_type(nm, is_ref=is_ref, is_const=is_const, allow_pair=allow_pair)
            txt = self._strip_ns(txt)
        elif tt == "template_type":
            return self._parse_template_type(tnode, is_ref=is_ref, is_const=is_const, allow_pair=allow_pair)

        clean = self._strip_ns(txt)
        if clean in UNSUPPORTED_STL_CONTAINERS:
            if allow_pair and clean == "pair":
                return CppTypeSpec(kind="pair", flow_type="Integer", is_ref=is_ref, is_const=is_const)
            self.warnings.error(
                f"STL container 'std::{clean}' is not supported yet in Flowgorithm (supported: std::vector, std::map, std::unordered_map).",
                tnode,
            )
            return CppTypeSpec(kind="scalar", flow_type="Integer", is_ref=is_ref, is_const=is_const)
        if clean in self.known_classes:
            return CppTypeSpec(kind="class", flow_type="Integer", class_name=clean, is_ref=is_ref, is_const=is_const)
        if clean == "void":
            return CppTypeSpec(kind="void", flow_type="None")
        if clean == "bool":
            return CppTypeSpec(kind="scalar", flow_type="Boolean", is_ref=is_ref, is_const=is_const)
        if clean in ("string", "wstring", "u8string", "string_view", "char", "wchar_t"):
            return CppTypeSpec(kind="scalar", flow_type="String", is_ref=is_ref, is_const=is_const)
        if any(fp in clean.split() or clean == fp for fp in ("float", "double")):
            return CppTypeSpec(kind="scalar", flow_type="Real", is_ref=is_ref, is_const=is_const)
        return CppTypeSpec(kind="scalar", flow_type="Integer", is_ref=is_ref, is_const=is_const)

    def _extract_template_type_arg(self, arg_node: Any) -> CppTypeSpec:
        if arg_node.type == "type_descriptor":
            return self.extract_type(
                arg_node.child_by_field_name("type"),
                arg_node.child_by_field_name("declarator"),
            )
        return self.extract_type(arg_node, None)

    def _parse_template_type(
        self,
        tnode: Any,
        is_ref: bool = False,
        is_const: bool = False,
        allow_pair: bool = False,
    ) -> CppTypeSpec:
        nm_node = tnode.child_by_field_name("name")
        tname = self._strip_ns(node_text(nm_node)) if nm_node is not None else self._strip_ns(node_text(tnode).split("<", 1)[0])
        if tname == "vector":
            args_node = tnode.child_by_field_name("arguments")
            elem_spec = CppTypeSpec(kind="scalar", flow_type="Integer")
            if args_node is not None and args_node.named_children:
                elem_spec = self._extract_template_type_arg(args_node.named_children[0])
            if elem_spec.kind in ("vector", "array", "map"):
                self.warnings.error(
                    f"Nested container std::vector<{elem_spec.kind}> is not supported yet in Flowgorithm (1D arrays only).",
                    tnode,
                )
                elem_spec = CppTypeSpec(kind="scalar", flow_type="Integer")
            return CppTypeSpec(
                kind="vector",
                flow_type=elem_spec.flow_type,
                elem_type=elem_spec,
                is_ref=is_ref,
                is_const=is_const,
            )

        if tname in ("map", "unordered_map"):
            args_node = tnode.child_by_field_name("arguments")
            type_args = list(args_node.named_children) if args_node is not None else []
            if len(type_args) < 2:
                self.warnings.error(
                    f"Map type 'std::{tname}<...>' requires key and value type arguments.",
                    tnode,
                )
                return CppTypeSpec(kind="scalar", flow_type="Integer", is_ref=is_ref, is_const=is_const)
            key_spec = self._extract_template_type_arg(type_args[0])
            val_spec = self._extract_template_type_arg(type_args[1])
            if key_spec.kind in ("vector", "array", "map"):
                self.warnings.error(
                    f"Nested container key type ({key_spec.kind}) in std::{tname}<...> is not supported yet in Flowgorithm.",
                    tnode,
                )
                key_spec = CppTypeSpec(kind="scalar", flow_type="Integer")
            if val_spec.kind in ("vector", "array", "map"):
                self.warnings.error(
                    f"Nested container value type ({val_spec.kind}) in std::{tname}<...> is not supported yet in Flowgorithm.",
                    tnode,
                )
                val_spec = CppTypeSpec(kind="scalar", flow_type="Integer")
            return CppTypeSpec(
                kind="map",
                flow_type=val_spec.flow_type,
                key_type=key_spec,
                val_type=val_spec,
                is_ordered_map=(tname == "map"),
                is_ref=is_ref,
                is_const=is_const,
            )

        if allow_pair and tname == "pair":
            args_node = tnode.child_by_field_name("arguments")
            type_args = list(args_node.named_children) if args_node is not None else []
            k_spec = self._extract_template_type_arg(type_args[0]) if len(type_args) >= 1 else CppTypeSpec("scalar", "Integer")
            v_spec = self._extract_template_type_arg(type_args[1]) if len(type_args) >= 2 else CppTypeSpec("scalar", "Integer")
            return CppTypeSpec(
                kind="pair",
                flow_type=v_spec.flow_type,
                key_type=k_spec,
                val_type=v_spec,
                is_ref=is_ref,
                is_const=is_const,
            )

        if tname in UNSUPPORTED_STL_CONTAINERS:
            self.warnings.error(
                f"STL container 'std::{tname}<...>' is not supported yet in Flowgorithm (supported: std::vector, std::map, std::unordered_map).",
                tnode,
            )
        else:
            self.warnings.error(f"Template type '{node_text(tnode)}' is not supported yet in Flowgorithm.", tnode)
        return CppTypeSpec(kind="scalar", flow_type="Integer", is_ref=is_ref, is_const=is_const)

    @staticmethod
    def _strip_ns(name: str) -> str:
        return name.split("::")[-1].strip()

    @staticmethod
    def _clean_comment(raw: str) -> str:
        raw = raw.strip()
        if raw.startswith("//"):
            return raw[2:].strip()
        if raw.startswith("/*") and raw.endswith("*/"):
            lines = [ln.strip().lstrip("*").strip() for ln in raw[2:-2].splitlines()]
            return " ".join(ln for ln in lines if ln)
        return raw

    def _extract_declarator_name(self, dnode: Any) -> str:
        if dnode is None:
            return ""
        if dnode.type in ("identifier", "field_identifier", "type_identifier", "qualified_identifier"):
            return node_text(dnode).strip()
        sub = dnode.child_by_field_name("declarator")
        if sub is not None:
            return self._extract_declarator_name(sub)
        for ch in dnode.named_children:
            res = self._extract_declarator_name(ch)
            if res:
                return res
        return ""

    def _contains_type(self, node: Any, target_type: str) -> bool:
        if node is None:
            return False
        if node.type == target_type:
            return True
        return any(self._contains_type(ch, target_type) for ch in node.named_children)

    def _find_first_of_type(self, node: Any, target_type: str) -> Any:
        if node is None:
            return None
        if node.type == target_type:
            return node
        for ch in node.named_children:
            found = self._find_first_of_type(ch, target_type)
            if found is not None:
                return found
        return None


# ==============================================================================
# 5. AST-TO-FLOWGORITHM MAPPER
# ==============================================================================

@dataclass
class VarBinding:
    cpp_name: str
    flow_name: str
    type_spec: CppTypeSpec
    size_var_name: str = ""
    size_is_ref_array: bool = False
    size_box_name: str = ""
    val_array_name: str = ""
    val_var_name: str = ""


@dataclass
class LoopGuard:
    break_flag: Optional[str] = None
    continue_flag: Optional[str] = None


class FunctionContext:
    """Manages per-function Flowgorithm variable declarations, lexical scopes, and guards."""

    def __init__(
        self,
        all_fn_names_lower: Set[str],
        current_class: Optional[CppClassDef] = None,
        self_id_var: str = "",
    ) -> None:
        self.ident_scope = IdentifierScope(forbidden_lower=all_fn_names_lower)
        self.declared_vars: Dict[str, Tuple[str, bool]] = {}
        self.canonical_name: Dict[str, str] = {}
        self.lexical_scopes: List[Dict[str, VarBinding]] = [{}]
        self.current_class = current_class
        self.self_id_var = self_id_var
        self.ret_var: str = ""
        self.ret_flag: Optional[str] = None
        self.loop_stack: List[LoopGuard] = []
        self.switch_break_stack: List[Optional[str]] = []
        self.lambda_return_as_continue: bool = False

    def push_scope(self) -> None:
        self.lexical_scopes.append({})

    def pop_scope(self) -> None:
        self.lexical_scopes.pop()

    def lookup(self, cpp_name: str) -> Optional[VarBinding]:
        for sc in reversed(self.lexical_scopes):
            if cpp_name in sc:
                return sc[cpp_name]
        return None

    def register_param(
        self,
        cpp_name: str,
        flow_name: str,
        tspec: CppTypeSpec,
        size_var: str = "",
        size_is_ref_array: bool = False,
        val_array_name: str = "",
    ) -> VarBinding:
        self.ident_scope.used_lower.add(flow_name.lower())
        if tspec.kind == "map":
            key_ft = tspec.key_type.flow_type if tspec.key_type else "Integer"
            val_ft = tspec.val_type.flow_type if tspec.val_type else "Integer"
            self.declared_vars[flow_name.lower()] = (key_ft, True)
            self.canonical_name[flow_name.lower()] = flow_name
            if val_array_name:
                self.ident_scope.used_lower.add(val_array_name.lower())
                self.declared_vars[val_array_name.lower()] = (val_ft, True)
                self.canonical_name[val_array_name.lower()] = val_array_name
        else:
            self.declared_vars[flow_name.lower()] = (tspec.flow_type, tspec.kind in ("array", "vector"))
            self.canonical_name[flow_name.lower()] = flow_name
        if size_var:
            self.ident_scope.used_lower.add(size_var.lower())
            self.declared_vars[size_var.lower()] = ("Integer", size_is_ref_array)
            self.canonical_name[size_var.lower()] = size_var
        binding = VarBinding(
            cpp_name,
            flow_name,
            tspec,
            size_var,
            size_is_ref_array,
            val_array_name=val_array_name,
        )
        self.lexical_scopes[0][cpp_name] = binding
        return binding

    def register_external_array(self, flow_name: str, flow_type: str) -> None:
        self.ident_scope.used_lower.add(flow_name.lower())
        self.declared_vars[flow_name.lower()] = (flow_type, True)
        self.canonical_name[flow_name.lower()] = flow_name

    def declare_local(
        self,
        cpp_name: str,
        tspec: CppTypeSpec,
        out_stmts: List[FprgStmt],
        is_array: bool = False,
        size_expr: str = "",
        reuse_if_compatible: bool = False,
    ) -> str:
        if reuse_if_compatible and not is_array:
            cand = to_camel_identifier(cpp_name)
            low = cand.lower()
            if (
                low in self.declared_vars
                and self.declared_vars[low] == (tspec.flow_type, False)
                and self.lookup(cpp_name) is None
            ):
                return self.canonical_name[low]

        flow_name = self.ident_scope.allocate(cpp_name)
        self.declared_vars[flow_name.lower()] = (tspec.flow_type, is_array)
        self.canonical_name[flow_name.lower()] = flow_name
        out_stmts.append(
            FprgDeclare(name=flow_name, var_type=tspec.flow_type, is_array=is_array, size=size_expr if is_array else "")
        )
        return flow_name

    def declare_temp(
        self,
        prefix: str,
        flow_type: str,
        out_stmts: List[FprgStmt],
        is_array: bool = False,
        size_expr: str = "",
    ) -> str:
        tname = self.ident_scope.allocate(prefix)
        self.declared_vars[tname.lower()] = (flow_type, is_array)
        self.canonical_name[tname.lower()] = tname
        out_stmts.append(
            FprgDeclare(name=tname, var_type=flow_type, is_array=is_array, size=size_expr if is_array else "")
        )
        return tname

    def active_guards(self) -> List[str]:
        guards: List[str] = []
        if self.ret_flag:
            guards.append(f"NOT {self.ret_flag}")
        if self.switch_break_stack and self.switch_break_stack[-1] is not None:
            guards.append(f"NOT {self.switch_break_stack[-1]}")
        if self.loop_stack:
            lg = self.loop_stack[-1]
            if lg.break_flag:
                guards.append(f"NOT {lg.break_flag}")
            if lg.continue_flag:
                guards.append(f"NOT {lg.continue_flag}")
        return guards


class CppToFlowgorithmMapper:
    """Lowers an ExtractedCppUnit into a complete Flowgorithm FprgProgram."""

    def __init__(
        self,
        unit: ExtractedCppUnit,
        warnings: DiagnosticCollector,
        program_name: str = "ConvertedProgram",
        max_objects: int = 128,
        vector_capacity: int = 128,
        map_capacity: int = 128,
    ) -> None:
        self.unit = unit
        self.warnings = warnings
        self.program_name = program_name
        self.max_objects = max_objects
        self.vector_capacity = vector_capacity
        self.map_capacity = map_capacity

        self.fn_name_scope = IdentifierScope()
        self.all_fn_names_lower: Set[str] = {"main"}
        self.needed_push_helpers: Set[str] = set()
        self.need_pop_helper: bool = False
        self.push_helper_names: Dict[str, str] = {}
        self.pop_helper_name: str = ""

        self.needed_map_find: Set[str] = set()
        self.needed_map_find_iter: Set[str] = set()
        self.needed_map_count: Set[str] = set()
        self.needed_map_get: Set[Tuple[str, str]] = set()
        self.needed_map_set: Set[Tuple[str, str]] = set()
        self.needed_map_set_ord: Set[Tuple[str, str]] = set()
        self.needed_map_erase: Set[Tuple[str, str]] = set()
        self.needed_map_erase_at: Set[Tuple[str, str]] = set()
        self.need_str_set_char: bool = False

        self.map_find_names: Dict[str, str] = {}
        self.map_find_iter_names: Dict[str, str] = {}
        self.map_count_names: Dict[str, str] = {}
        self.map_get_names: Dict[Tuple[str, str], str] = {}
        self.map_set_names: Dict[Tuple[str, str], str] = {}
        self.map_set_ord_names: Dict[Tuple[str, str], str] = {}
        self.map_erase_names: Dict[Tuple[str, str], str] = {}
        self.map_erase_at_names: Dict[Tuple[str, str], str] = {}
        self.str_set_char_name: str = ""

        self.const_expr_map: Dict[str, Tuple[str, str]] = {}

    def build_program(self) -> FprgProgram:
        self._assign_global_names()
        self._compute_class_dependencies()

        for mname, mval in self.unit.macros.items():
            ft = "Real" if "." in mval else ("String" if mval.startswith('"') else "Integer")
            self.const_expr_map[mname] = (mval, ft)

        dummy_ctx = FunctionContext(self.all_fn_names_lower)
        for cname, cspec, cval_node in self.unit.global_consts:
            expr_str, _ = self._lower_expr(cval_node, dummy_ctx, [])
            self.const_expr_map[cname] = (expr_str, cspec.flow_type)

        functions: List[FprgFunction] = [self._lower_main()]
        for cname in self.unit.class_order:
            cdef = self.unit.classes[cname]
            for ctor in cdef.constructors:
                functions.append(self._lower_constructor(cdef, ctor))
            for meth in cdef.methods:
                functions.append(self._lower_func_or_method(meth, owner_cdef=cdef))

        for ff in self.unit.free_functions:
            functions.append(self._lower_func_or_method(ff, owner_cdef=None))

        for ftype in sorted(self.needed_push_helpers):
            functions.append(self._build_vec_push_helper(ftype))
        if self.need_pop_helper:
            functions.append(self._build_vec_pop_helper())
        for kt in sorted(self.needed_map_find):
            functions.append(self._build_map_find_helper(kt))
        for kt in sorted(self.needed_map_find_iter):
            functions.append(self._build_map_find_iter_helper(kt))
        for kt in sorted(self.needed_map_count):
            functions.append(self._build_map_count_helper(kt))
        for kt, vt in sorted(self.needed_map_get):
            functions.append(self._build_map_get_helper(kt, vt))
        for kt, vt in sorted(self.needed_map_set):
            functions.append(self._build_map_set_helper(kt, vt, ordered=False))
        for kt, vt in sorted(self.needed_map_set_ord):
            functions.append(self._build_map_set_helper(kt, vt, ordered=True))
        for kt, vt in sorted(self.needed_map_erase):
            functions.append(self._build_map_erase_helper(kt, vt))
        for kt, vt in sorted(self.needed_map_erase_at):
            functions.append(self._build_map_erase_at_helper(kt, vt))
        if self.need_str_set_char:
            functions.append(self._build_str_set_char_helper())

        return FprgProgram(name=self.program_name, functions=functions)

    def _assign_global_names(self) -> None:
        all_ftypes = ("Integer", "Real", "String", "Boolean")
        for ft in all_ftypes:
            hname = self.fn_name_scope.allocate(f"vecPushBack{ft}", reserved_suffix="Fn")
            self.push_helper_names[ft] = hname
            self.all_fn_names_lower.add(hname.lower())
        self.pop_helper_name = self.fn_name_scope.allocate("vecPopBack", reserved_suffix="Fn")
        self.all_fn_names_lower.add(self.pop_helper_name.lower())

        for kt in all_ftypes:
            nm = self.fn_name_scope.allocate(f"mapFind{kt}", reserved_suffix="Fn")
            self.map_find_names[kt] = nm
            self.all_fn_names_lower.add(nm.lower())
            nm_it = self.fn_name_scope.allocate(f"mapFindIter{kt}", reserved_suffix="Fn")
            self.map_find_iter_names[kt] = nm_it
            self.all_fn_names_lower.add(nm_it.lower())
            nm_c = self.fn_name_scope.allocate(f"mapCount{kt}", reserved_suffix="Fn")
            self.map_count_names[kt] = nm_c
            self.all_fn_names_lower.add(nm_c.lower())
            for vt in all_ftypes:
                nm_g = self.fn_name_scope.allocate(f"mapGet{kt}{vt}", reserved_suffix="Fn")
                self.map_get_names[(kt, vt)] = nm_g
                self.all_fn_names_lower.add(nm_g.lower())
                nm_s = self.fn_name_scope.allocate(f"mapSet{kt}{vt}", reserved_suffix="Fn")
                self.map_set_names[(kt, vt)] = nm_s
                self.all_fn_names_lower.add(nm_s.lower())
                if kt != "Boolean":
                    nm_so = self.fn_name_scope.allocate(f"mapSetOrd{kt}{vt}", reserved_suffix="Fn")
                    self.map_set_ord_names[(kt, vt)] = nm_so
                    self.all_fn_names_lower.add(nm_so.lower())
                nm_e = self.fn_name_scope.allocate(f"mapErase{kt}{vt}", reserved_suffix="Fn")
                self.map_erase_names[(kt, vt)] = nm_e
                self.all_fn_names_lower.add(nm_e.lower())
                nm_ea = self.fn_name_scope.allocate(f"mapEraseAt{kt}{vt}", reserved_suffix="Fn")
                self.map_erase_at_names[(kt, vt)] = nm_ea
                self.all_fn_names_lower.add(nm_ea.lower())

        self.str_set_char_name = self.fn_name_scope.allocate("strSetChar", reserved_suffix="Fn")
        self.all_fn_names_lower.add(self.str_set_char_name.lower())

        for cname in self.unit.class_order:
            cdef = self.unit.classes[cname]
            if not cdef.constructors:
                cdef.constructors.append(CppFuncDef(
                    cpp_name=cname,
                    return_type=CppTypeSpec(kind="class", flow_type="Integer", class_name=cname),
                    params=[],
                    body_node=None,
                    is_constructor=True,
                    owner_class=cname,
                ))
            for ctor in cdef.constructors:
                ctor.flow_name = self.fn_name_scope.allocate(f"new_{cname}", reserved_suffix="Fn")
                self.all_fn_names_lower.add(ctor.flow_name.lower())
            for meth in cdef.methods:
                meth.flow_name = self.fn_name_scope.allocate(f"{cname}_{meth.cpp_name}", reserved_suffix="Fn")
                self.all_fn_names_lower.add(meth.flow_name.lower())

        for ff in self.unit.free_functions:
            ff.flow_name = self.fn_name_scope.allocate(ff.cpp_name, reserved_suffix="Fn")
            self.all_fn_names_lower.add(ff.flow_name.lower())

        arr_scope = IdentifierScope(forbidden_lower=self.all_fn_names_lower)
        for cname in self.unit.class_order:
            cdef = self.unit.classes[cname]
            cdef.count_array_name = arr_scope.allocate(f"{cname}_count")
            for f in cdef.fields:
                if f.is_static:
                    cdef.static_array_names[f.name] = arr_scope.allocate(f"{cname}_static_{f.name}")
                else:
                    cdef.field_array_names[f.name] = arr_scope.allocate(f"{cname}_{f.name}")

    def _compute_class_dependencies(self) -> None:
        all_funcs: List[CppFuncDef] = []
        for cname in self.unit.class_order:
            cdef = self.unit.classes[cname]
            all_funcs.extend(cdef.constructors)
            all_funcs.extend(cdef.methods)
        all_funcs.extend(self.unit.free_functions)

        direct_classes: Dict[str, Set[str]] = {}
        call_edges: Dict[str, Set[str]] = {}
        free_by_name: Dict[str, List[CppFuncDef]] = {}
        for ff in self.unit.free_functions:
            free_by_name.setdefault(ff.cpp_name, []).append(ff)

        for fn in all_funcs:
            used_cls: Set[str] = set()
            edges: Set[str] = set()
            if fn.owner_class:
                used_cls.add(fn.owner_class)
            if fn.return_type.class_name:
                used_cls.add(fn.return_type.class_name)
            if fn.return_type.elem_type and fn.return_type.elem_type.class_name:
                used_cls.add(fn.return_type.elem_type.class_name)
            if fn.return_type.key_type and fn.return_type.key_type.class_name:
                used_cls.add(fn.return_type.key_type.class_name)
            if fn.return_type.val_type and fn.return_type.val_type.class_name:
                used_cls.add(fn.return_type.val_type.class_name)
            for p in fn.params:
                if p.type_spec.class_name:
                    used_cls.add(p.type_spec.class_name)
                if p.type_spec.elem_type and p.type_spec.elem_type.class_name:
                    used_cls.add(p.type_spec.elem_type.class_name)
                if p.type_spec.key_type and p.type_spec.key_type.class_name:
                    used_cls.add(p.type_spec.key_type.class_name)
                if p.type_spec.val_type and p.type_spec.val_type.class_name:
                    used_cls.add(p.type_spec.val_type.class_name)

            def scan(n: Any, in_init_list: bool = False) -> None:
                if n is None:
                    return
                txt = node_text(n).strip()
                if n.type in ("type_identifier", "identifier", "qualified_identifier"):
                    base = txt.split("::")[0].strip()
                    is_own_base_init = (
                        in_init_list
                        and fn.is_constructor
                        and fn.owner_class is not None
                        and base in self.unit.classes[fn.owner_class].base_classes
                    )
                    if base in self.unit.classes and not is_own_base_init:
                        used_cls.add(base)
                    if txt in free_by_name:
                        for target in free_by_name[txt]:
                            edges.add(target.flow_name)
                if n.type == "field_expression":
                    fld = n.child_by_field_name("field")
                    mname = node_text(fld).strip()
                    for cname_cand, cdef_cand in self.unit.classes.items():
                        for m in cdef_cand.methods:
                            if m.cpp_name == mname:
                                used_cls.add(cname_cand)
                                edges.add(m.flow_name)
                for ch in n.named_children:
                    scan(ch, in_init_list=in_init_list)

            scan(fn.init_list_node, in_init_list=True)
            scan(fn.body_node, in_init_list=False)
            direct_classes[fn.flow_name] = used_cls
            call_edges[fn.flow_name] = edges

        changed = True
        while changed:
            changed = False
            for fn in all_funcs:
                cur = direct_classes[fn.flow_name]
                before = len(cur)
                for callee_flow in list(call_edges[fn.flow_name]):
                    cur |= direct_classes.get(callee_flow, set())
                if len(cur) > before:
                    changed = True

        for fn in all_funcs:
            fn.needed_classes = [c for c in self.unit.class_order if c in direct_classes[fn.flow_name]]

    def _lower_main(self) -> FprgFunction:
        ctx = FunctionContext(self.all_fn_names_lower)
        body_stmts: List[FprgStmt] = []

        for cmt in self.unit.top_comments[:3]:
            body_stmts.append(FprgComment(text=cmt))

        if self.unit.class_order:
            body_stmts.append(FprgComment(text="Parallel-array object stores for C++ classes"))
        for cname in self.unit.class_order:
            cdef = self.unit.classes[cname]
            ctx.register_external_array(cdef.count_array_name, "Integer")
            body_stmts.append(FprgDeclare(name=cdef.count_array_name, var_type="Integer", is_array=True, size="1"))
            body_stmts.append(FprgAssign(variable=f"{cdef.count_array_name}[0]", expression="0"))

            for f in cdef.fields:
                if f.is_static:
                    sname = cdef.static_array_names[f.name]
                    ctx.register_external_array(sname, f.type_spec.flow_type)
                    body_stmts.append(FprgDeclare(name=sname, var_type=f.type_spec.flow_type, is_array=True, size="1"))
                    init_expr = f.type_spec.default_literal()
                    if f.default_node is not None:
                        init_expr, _ = self._lower_init_value(f.default_node, f.type_spec, ctx, body_stmts)
                    body_stmts.append(FprgAssign(variable=f"{sname}[0]", expression=init_expr))
                else:
                    aname = cdef.field_array_names[f.name]
                    ctx.register_external_array(aname, f.type_spec.flow_type)
                    body_stmts.append(
                        FprgDeclare(name=aname, var_type=f.type_spec.flow_type, is_array=True, size=str(self.max_objects))
                    )

        if self.unit.main_func is not None and self.unit.main_func.body_node is not None:
            if self._has_early_return(self.unit.main_func.body_node):
                ctx.ret_flag = ctx.declare_temp("hasReturned", "Boolean", body_stmts)
                body_stmts.append(FprgAssign(variable=ctx.ret_flag, expression="false"))
            self._lower_block_children(self.unit.main_func.body_node.named_children, ctx, body_stmts, is_tail_of_func=True)
        else:
            self.warnings.warn("No 'main()' entry function found in C++ source; generated Main stub.")

        return FprgFunction(name="Main", return_type="None", return_variable="", parameters=[], body=body_stmts)

    def _lower_constructor(self, cdef: CppClassDef, ctor: CppFuncDef) -> FprgFunction:
        self_var = "selfId"
        ctx = FunctionContext(self.all_fn_names_lower, current_class=cdef, self_id_var=self_var)
        ctx.ident_scope.used_lower.add(self_var.lower())

        fprg_params: List[FprgParam] = []
        for p in ctor.params:
            self._bind_cpp_param(p, ctx, fprg_params)
        for cls_nm in ctor.needed_classes:
            for sp in self.unit.classes[cls_nm].store_params():
                ctx.register_external_array(sp.name, sp.param_type)
                fprg_params.append(sp)

        body: List[FprgStmt] = [
            FprgComment(text=f"Constructor {cdef.name}::{ctor.cpp_name} -> allocates and initializes Object ID"),
        ]
        ctx.declared_vars[self_var.lower()] = ("Integer", False)
        ctx.canonical_name[self_var.lower()] = self_var
        ctx.ret_var = self_var
        body.append(FprgDeclare(name=self_var, var_type="Integer", is_array=False, size=""))
        body.append(FprgAssign(variable=self_var, expression=f"{cdef.count_array_name}[0]"))
        body.append(FprgAssign(variable=f"{cdef.count_array_name}[0]", expression=f"{cdef.count_array_name}[0] + 1"))

        for f in cdef.fields:
            if not f.is_static:
                arr_nm = cdef.field_array_names[f.name]
                def_expr = f.type_spec.default_literal()
                if f.default_node is not None:
                    def_expr, _ = self._lower_init_value(f.default_node, f.type_spec, ctx, body)
                body.append(FprgAssign(variable=f"{arr_nm}[{self_var}]", expression=def_expr))

        if ctor.init_list_node is not None:
            self._apply_ctor_init_list(cdef, ctor.init_list_node, self_var, ctx, body)

        if ctor.body_node is not None:
            if self._has_early_return(ctor.body_node):
                ctx.ret_flag = ctx.declare_temp("hasReturned", "Boolean", body)
                body.append(FprgAssign(variable=ctx.ret_flag, expression="false"))
            self._lower_block_children(ctor.body_node.named_children, ctx, body, is_tail_of_func=True)

        return FprgFunction(
            name=ctor.flow_name,
            return_type="Integer",
            return_variable=self_var,
            parameters=fprg_params,
            body=body,
        )

    def _apply_ctor_init_list(
        self,
        cdef: CppClassDef,
        init_list_node: Any,
        self_var: str,
        ctx: FunctionContext,
        body: List[FprgStmt],
    ) -> None:
        for fi in init_list_node.named_children:
            if fi.type != "field_initializer" or len(fi.named_children) < 2:
                continue
            target_node = fi.named_children[0]
            arg_container = fi.named_children[1]
            tname = node_text(target_node).split("::")[-1].strip()
            arg_nodes = list(arg_container.named_children)

            if tname in cdef.base_classes and tname in self.unit.classes:
                bdef = self.unit.classes[tname]
                bctor = self._resolve_overload(bdef.constructors, len(arg_nodes))
                if bctor is not None:
                    eval_args = [self._lower_expr(ba, ctx, body)[0] for ba in arg_nodes]
                    ctx.push_scope()
                    for bp, aexpr in zip(bctor.params, eval_args):
                        tmp = ctx.declare_local(f"base_{bp.name}", bp.type_spec, body)
                        body.append(FprgAssign(variable=tmp, expression=aexpr))
                        ctx.lexical_scopes[-1][bp.name] = VarBinding(bp.name, tmp, bp.type_spec)
                    if bctor.init_list_node is not None:
                        self._apply_ctor_init_list(cdef, bctor.init_list_node, self_var, ctx, body)
                    if bctor.body_node is not None:
                        self._lower_block_children(bctor.body_node.named_children, ctx, body, is_tail_of_func=True)
                    ctx.pop_scope()
                continue

            fld = cdef.get_field(tname)
            if fld is not None and not fld.is_static:
                arr_nm = cdef.field_array_names[fld.name]
                if fld.type_spec.kind == "class" and fld.type_spec.class_name in self.unit.classes:
                    val_expr = self._build_ctor_call_expr(fld.type_spec.class_name, arg_nodes, ctx, body)
                elif arg_nodes:
                    val_expr, _ = self._lower_expr(arg_nodes[0], ctx, body)
                else:
                    val_expr = fld.type_spec.default_literal()
                body.append(FprgAssign(variable=f"{arr_nm}[{self_var}]", expression=val_expr))

    def _lower_func_or_method(self, fn: CppFuncDef, owner_cdef: Optional[CppClassDef]) -> FprgFunction:
        is_instance_method = (owner_cdef is not None and not fn.is_static)
        self_var = "selfId" if is_instance_method else ""
        ctx = FunctionContext(self.all_fn_names_lower, current_class=owner_cdef, self_id_var=self_var)

        fprg_params: List[FprgParam] = []
        if is_instance_method:
            ctx.ident_scope.used_lower.add(self_var.lower())
            ctx.declared_vars[self_var.lower()] = ("Integer", False)
            ctx.canonical_name[self_var.lower()] = self_var
            fprg_params.append(FprgParam(name=self_var, param_type="Integer", is_array=False))

        for p in fn.params:
            self._bind_cpp_param(p, ctx, fprg_params)

        for cls_nm in fn.needed_classes:
            for sp in self.unit.classes[cls_nm].store_params():
                ctx.register_external_array(sp.name, sp.param_type)
                fprg_params.append(sp)

        body: List[FprgStmt] = []
        ret_flow_type = fn.return_type.flow_type if fn.return_type.kind != "void" else "None"
        if fn.return_type.kind in ("vector", "array", "map"):
            self.warnings.error(
                f"Function '{fn.cpp_name}' returns a {fn.return_type.kind}, which Flowgorithm forbids; pass it by reference instead.",
                fn.body_node,
            )
            ret_flow_type = "None"

        ret_var_name = ""
        if ret_flow_type != "None":
            ret_var_name = ctx.declare_temp("retVal", ret_flow_type, body)
            ctx.ret_var = ret_var_name
            body.append(FprgAssign(variable=ret_var_name, expression=fn.return_type.default_literal()))

        if fn.body_node is not None:
            if self._has_early_return(fn.body_node):
                ctx.ret_flag = ctx.declare_temp("hasReturned", "Boolean", body)
                body.append(FprgAssign(variable=ctx.ret_flag, expression="false"))
            self._lower_block_children(fn.body_node.named_children, ctx, body, is_tail_of_func=True)

        return FprgFunction(
            name=fn.flow_name,
            return_type=ret_flow_type,
            return_variable=ret_var_name,
            parameters=fprg_params,
            body=body,
        )

    def _bind_cpp_param(self, p: CppParamDef, ctx: FunctionContext, fprg_params: List[FprgParam]) -> None:
        if p.type_spec.kind == "map":
            mutable_ref = (p.type_spec.is_ref and not p.type_spec.is_const)
            key_ft = p.type_spec.key_type.flow_type if p.type_spec.key_type else "Integer"
            val_ft = p.type_spec.val_type.flow_type if p.type_spec.val_type else "Integer"
            keys_name = ctx.ident_scope.allocate(f"{p.name}Keys")
            vals_name = ctx.ident_scope.allocate(f"{p.name}Vals")
            sz_name = ctx.ident_scope.allocate(f"{p.name}Size")
            fprg_params.append(FprgParam(name=keys_name, param_type=key_ft, is_array=True))
            fprg_params.append(FprgParam(name=vals_name, param_type=val_ft, is_array=True))
            fprg_params.append(FprgParam(name=sz_name, param_type="Integer", is_array=mutable_ref))
            ctx.register_param(
                p.name,
                keys_name,
                p.type_spec,
                size_var=sz_name,
                size_is_ref_array=mutable_ref,
                val_array_name=vals_name,
            )
            return
        pname = ctx.ident_scope.allocate(p.name)
        if p.type_spec.kind == "vector":
            mutable_ref = (p.type_spec.is_ref and not p.type_spec.is_const)
            sz_name = ctx.ident_scope.allocate(f"{pname}Size")
            fprg_params.append(FprgParam(name=pname, param_type=p.type_spec.flow_type, is_array=True))
            fprg_params.append(FprgParam(name=sz_name, param_type="Integer", is_array=mutable_ref))
            ctx.register_param(p.name, pname, p.type_spec, size_var=sz_name, size_is_ref_array=mutable_ref)
        elif p.type_spec.kind == "array":
            fprg_params.append(FprgParam(name=pname, param_type=p.type_spec.flow_type, is_array=True))
            ctx.register_param(p.name, pname, p.type_spec)
        else:
            if p.type_spec.is_ref and not p.type_spec.is_const and p.type_spec.kind == "scalar":
                self.warnings.warn(
                    f"Non-const scalar reference parameter '{p.name}' is passed by value in Flowgorithm (only arrays pass by reference)."
                )
            fprg_params.append(FprgParam(name=pname, param_type=p.type_spec.flow_type, is_array=False))
            ctx.register_param(p.name, pname, p.type_spec)

    def _lower_block_children(
        self,
        nodes: List[Any],
        ctx: FunctionContext,
        out: List[FprgStmt],
        is_tail_of_func: bool = False,
    ) -> None:
        total = len(nodes)
        for idx, st_node in enumerate(nodes):
            is_last = (idx == total - 1)
            self._lower_stmt(st_node, ctx, out, is_tail_stmt=(is_tail_of_func and is_last))
            if not is_last and self._stmt_may_jump(st_node):
                guards = ctx.active_guards()
                if guards:
                    rem_stmts: List[FprgStmt] = []
                    self._lower_block_children(nodes[idx + 1 :], ctx, rem_stmts, is_tail_of_func=is_tail_of_func)
                    if rem_stmts:
                        out.append(FprgIf(expression=" AND ".join(guards), then_branch=rem_stmts, else_branch=[]))
                    return

    def _lower_stmt(self, node: Any, ctx: FunctionContext, out: List[FprgStmt], is_tail_stmt: bool = False) -> None:
        if node is None:
            return
        nt = node.type
        if nt == "comment":
            txt = CppAstExtractor._clean_comment(node_text(node))
            if txt:
                out.append(FprgComment(text=txt))
        elif nt == "compound_statement":
            ctx.push_scope()
            self._lower_block_children(node.named_children, ctx, out, is_tail_of_func=is_tail_stmt)
            ctx.pop_scope()
        elif nt == "declaration":
            self._lower_local_declaration(node, ctx, out)
        elif nt == "expression_statement":
            if node.named_children:
                self._lower_expr_stmt(node.named_children[0], ctx, out)
        elif nt == "if_statement":
            self._lower_if(node, ctx, out, is_tail_stmt=is_tail_stmt)
        elif nt == "while_statement":
            self._lower_while(node, ctx, out)
        elif nt == "do_statement":
            self._lower_do_while(node, ctx, out)
        elif nt == "for_statement":
            self._lower_for(node, ctx, out)
        elif nt == "for_range_loop":
            self._lower_range_for(node, ctx, out)
        elif nt == "switch_statement":
            self._lower_switch(node, ctx, out)
        elif nt == "return_statement":
            self._lower_return(node, ctx, out, is_tail_stmt=is_tail_stmt)
        elif nt == "break_statement":
            if ctx.switch_break_stack:
                sw_brk = ctx.switch_break_stack[-1]
                if sw_brk is not None:
                    out.append(FprgAssign(variable=sw_brk, expression="true"))
            elif ctx.loop_stack and ctx.loop_stack[-1].break_flag:
                out.append(FprgAssign(variable=ctx.loop_stack[-1].break_flag, expression="true"))
        elif nt == "continue_statement":
            if ctx.loop_stack and ctx.loop_stack[-1].continue_flag:
                out.append(FprgAssign(variable=ctx.loop_stack[-1].continue_flag, expression="true"))
        elif nt in ("try_statement", "throw_statement"):
            self.warnings.error("C++ exceptions ('try'/'catch'/'throw') are not supported yet in Flowgorithm.", node)
            out.append(FprgComment(text="UNSUPPORTED: C++ exception handling"))
        elif nt == "goto_statement":
            self.warnings.error("C++ 'goto' is not supported yet in structured Flowgorithm flowcharts.", node)
            out.append(FprgComment(text="UNSUPPORTED: goto statement"))
        elif nt in ("labeled_statement", "co_return_statement", "co_yield_statement", "gnu_asm_expression", "asm_statement", "static_assert_declaration", "enum_specifier", "union_specifier", "class_specifier", "struct_specifier"):
            self.warnings.error(f"C++ statement '{nt}' is not supported yet in Flowgorithm.", node)
            out.append(FprgComment(text=f"UNSUPPORTED: {nt}"))
        elif nt in ("using_declaration", "alias_declaration", "type_definition", "empty_declaration"):
            return
        elif nt in (
            "assignment_expression", "update_expression", "call_expression",
            "binary_expression", "unary_expression", "comma_expression",
            "conditional_expression", "parenthesized_expression", "identifier",
            "field_expression", "subscript_expression", "pointer_expression",
            "new_expression", "delete_expression", "lambda_expression", "cast_expression",
        ):
            self._lower_expr_stmt(node, ctx, out)
        else:
            self.warnings.error(f"Unsupported C++ statement '{nt}'.", node)
            out.append(FprgComment(text=f"UNSUPPORTED: {nt}"))

    def _lower_local_declaration(self, decl_node: Any, ctx: FunctionContext, out: List[FprgStmt]) -> None:
        extractor = CppAstExtractor(self.warnings)
        extractor.known_classes = set(self.unit.classes.keys())
        is_const = any(c.type == "type_qualifier" and "const" in node_text(c) for c in decl_node.named_children)
        is_static = any(
            c.type == "storage_class_specifier" and node_text(c).strip() == "static"
            for c in decl_node.named_children
        )
        if is_static:
            self.warnings.error(
                "Function-local 'static' variables are not supported yet in Flowgorithm.",
                decl_node,
            )
        type_node = decl_node.child_by_field_name("type")

        declarators = [
            c for c in decl_node.named_children
            if c != type_node and c.type not in (
                "storage_class_specifier", "type_qualifier", "primitive_type",
                "type_identifier", "sized_type_specifier", "qualified_identifier",
                "template_type", "placeholder_type_specifier", "auto"
            )
        ]

        for d in declarators:
            target = d.child_by_field_name("declarator") if d.type == "init_declarator" else d
            val_node = d.child_by_field_name("value") if d.type == "init_declarator" else None
            if target is not None and (
                target.type == "structured_binding_declarator"
                or extractor._contains_type(target, "structured_binding_declarator")
            ):
                self.warnings.error(
                    "Structured binding declarations outside range-based for loops are not supported yet.",
                    d,
                )
                continue
            cpp_name = extractor._extract_declarator_name(target)
            if not cpp_name:
                continue
            tspec = extractor.extract_type(type_node, target, is_const=is_const)

            pre_inferred_expr: Optional[str] = None
            if (tspec.kind == "auto" or (tspec.kind == "map_iter" and tspec.iter_target is None)) and val_node is not None:
                if val_node.type == "identifier":
                    src_b = ctx.lookup(node_text(val_node).strip())
                    if src_b is not None and src_b.type_spec.kind in ("map", "vector"):
                        tspec = CppTypeSpec(
                            kind=src_b.type_spec.kind,
                            flow_type=src_b.type_spec.flow_type,
                            elem_type=src_b.type_spec.elem_type,
                            key_type=src_b.type_spec.key_type,
                            val_type=src_b.type_spec.val_type,
                            is_ordered_map=src_b.type_spec.is_ordered_map,
                            is_ref=tspec.is_ref,
                            is_const=tspec.is_const,
                        )
                    else:
                        probe_pre: List[FprgStmt] = []
                        pre_inferred_expr, inferred = self._lower_expr(val_node, ctx, probe_pre)
                        out.extend(probe_pre)
                        tspec = inferred
                else:
                    probe_pre = []
                    pre_inferred_expr, inferred = self._lower_expr(val_node, ctx, probe_pre)
                    out.extend(probe_pre)
                    tspec = inferred

            if tspec.kind == "map":
                self._declare_map_var(cpp_name, tspec, val_node, ctx, out)
            elif tspec.kind == "vector":
                self._declare_vector_var(cpp_name, tspec, val_node, ctx, out)
            elif tspec.kind == "array":
                sz_str = str(self.vector_capacity)
                if tspec.array_size_node is not None:
                    sz_str, _ = self._lower_expr(tspec.array_size_node, ctx, out)
                elif val_node is not None and val_node.type == "initializer_list":
                    sz_str = str(max(1, len(val_node.named_children)))
                flow_nm = ctx.declare_local(cpp_name, tspec, out, is_array=True, size_expr=sz_str)
                ctx.lexical_scopes[-1][cpp_name] = VarBinding(cpp_name, flow_nm, tspec)
                if val_node is not None and val_node.type == "initializer_list":
                    for i_idx, elem_n in enumerate(val_node.named_children):
                        e_str, _ = self._lower_expr(elem_n, ctx, out)
                        out.append(FprgAssign(variable=f"{flow_nm}[{i_idx}]", expression=e_str))
            elif tspec.kind == "class" and tspec.class_name in self.unit.classes:
                flow_nm = ctx.declare_local(cpp_name, tspec, out, is_array=False)
                ctx.lexical_scopes[-1][cpp_name] = VarBinding(cpp_name, flow_nm, tspec)
                if pre_inferred_expr is not None:
                    init_expr = pre_inferred_expr
                else:
                    init_expr = self._resolve_object_init(tspec.class_name, val_node, ctx, out)
                out.append(FprgAssign(variable=flow_nm, expression=init_expr))
            else:
                flow_nm = ctx.declare_local(cpp_name, tspec, out, is_array=False, reuse_if_compatible=True)
                ctx.lexical_scopes[-1][cpp_name] = VarBinding(cpp_name, flow_nm, tspec)
                if pre_inferred_expr is not None:
                    out.append(FprgAssign(variable=flow_nm, expression=pre_inferred_expr))
                elif val_node is not None:
                    v_str, _ = self._lower_init_value(val_node, tspec, ctx, out)
                    out.append(FprgAssign(variable=flow_nm, expression=v_str))

    def _get_map_set_helper(self, kt: str, vt: str, ordered: bool) -> str:
        if ordered and kt != "Boolean":
            self.needed_map_set_ord.add((kt, vt))
            return self.map_set_ord_names[(kt, vt)]
        self.needed_map_set.add((kt, vt))
        return self.map_set_names[(kt, vt)]

    def _extract_pair_exprs(
        self,
        pair_node: Any,
        ctx: FunctionContext,
        out: List[FprgStmt],
    ) -> Optional[Tuple[str, str]]:
        if pair_node is None:
            return None
        if pair_node.type in ("initializer_list", "argument_list") and len(pair_node.named_children) >= 2:
            k_expr, _ = self._lower_expr(pair_node.named_children[0], ctx, out)
            v_expr, _ = self._lower_expr(pair_node.named_children[1], ctx, out)
            return k_expr, v_expr
        if pair_node.type == "call_expression":
            fn_txt = node_text(pair_node.child_by_field_name("function")).strip()
            fn_base = fn_txt.split("<", 1)[0].split("::")[-1].strip()
            args_n = pair_node.child_by_field_name("arguments")
            if fn_base in ("make_pair", "pair") and args_n is not None and len(args_n.named_children) >= 2:
                k_expr, _ = self._lower_expr(args_n.named_children[0], ctx, out)
                v_expr, _ = self._lower_expr(args_n.named_children[1], ctx, out)
                return k_expr, v_expr
        return None

    def _declare_map_var(
        self,
        cpp_name: str,
        tspec: CppTypeSpec,
        val_node: Any,
        ctx: FunctionContext,
        out: List[FprgStmt],
    ) -> None:
        key_spec = tspec.key_type or CppTypeSpec("scalar", "Integer")
        val_spec = tspec.val_type or CppTypeSpec("scalar", "Integer")
        kt = key_spec.flow_type
        vt = val_spec.flow_type

        init_pairs: List[Any] = []
        copy_src: Optional[VarBinding] = None
        cap_expr = str(self.map_capacity)

        if val_node is not None:
            if val_node.type == "initializer_list":
                init_pairs = list(val_node.named_children)
                cap_expr = str(max(self.map_capacity, len(init_pairs) * 2))
            elif val_node.type == "argument_list" and len(val_node.named_children) == 1:
                arg0 = val_node.named_children[0]
                if arg0.type == "initializer_list":
                    init_pairs = list(arg0.named_children)
                    cap_expr = str(max(self.map_capacity, len(init_pairs) * 2))
                elif arg0.type == "identifier":
                    sb = ctx.lookup(node_text(arg0).strip())
                    if sb is not None and sb.type_spec.kind == "map":
                        copy_src = sb
            elif val_node.type == "identifier":
                sb = ctx.lookup(node_text(val_node).strip())
                if sb is not None and sb.type_spec.kind == "map":
                    copy_src = sb

        keys_nm = ctx.declare_local(f"{cpp_name}Keys", key_spec, out, is_array=True, size_expr=cap_expr)
        vals_nm = ctx.declare_local(f"{cpp_name}Vals", val_spec, out, is_array=True, size_expr=cap_expr)
        sz_nm = ctx.declare_temp(f"{keys_nm}Size", "Integer", out)
        ctx.lexical_scopes[-1][cpp_name] = VarBinding(
            cpp_name,
            keys_nm,
            tspec,
            size_var_name=sz_nm,
            val_array_name=vals_nm,
        )

        if copy_src is not None:
            src_sz = f"{copy_src.size_var_name}[0]" if copy_src.size_is_ref_array else copy_src.size_var_name
            out.append(FprgAssign(variable=sz_nm, expression=src_sz))
            kvar = ctx.declare_temp("mapCopyIdx", "Integer", out)
            out.append(FprgFor(
                variable=kvar,
                start="0",
                end=f"{sz_nm} - 1",
                direction="inc",
                step="1",
                body=[
                    FprgAssign(variable=f"{keys_nm}[{kvar}]", expression=f"{copy_src.flow_name}[{kvar}]"),
                    FprgAssign(variable=f"{vals_nm}[{kvar}]", expression=f"{copy_src.val_array_name}[{kvar}]"),
                ],
            ))
        else:
            out.append(FprgAssign(variable=sz_nm, expression="0"))
            set_fn = self._get_map_set_helper(kt, vt, tspec.is_ordered_map)
            for pnode in init_pairs:
                kv = self._extract_pair_exprs(pnode, ctx, out)
                if kv is None:
                    self.warnings.error(f"Unsupported map initializer entry '{node_text(pnode).strip()}'.", pnode)
                    continue
                k_expr, v_expr = kv
                out.append(FprgAssign(
                    variable=sz_nm,
                    expression=f"{set_fn}({keys_nm}, {vals_nm}, {sz_nm}, {k_expr}, {v_expr})",
                ))

    def _declare_vector_var(
        self,
        cpp_name: str,
        tspec: CppTypeSpec,
        val_node: Any,
        ctx: FunctionContext,
        out: List[FprgStmt],
    ) -> None:
        cap_expr = str(self.vector_capacity)
        init_elems: List[Any] = []
        sized_count_expr: Optional[str] = None
        sized_fill_expr: Optional[str] = None

        if val_node is not None:
            if val_node.type == "initializer_list":
                init_elems = list(val_node.named_children)
                cap_expr = str(max(self.vector_capacity, len(init_elems) * 2))
            elif val_node.type == "argument_list":
                args = list(val_node.named_children)
                if len(args) >= 1:
                    sized_count_expr, _ = self._lower_expr(args[0], ctx, out)
                    cap_expr = f"({sized_count_expr}) + {self.vector_capacity}"
                    if len(args) >= 2:
                        sized_fill_expr, _ = self._lower_expr(args[1], ctx, out)
                    else:
                        sized_fill_expr = tspec.elem_type.default_literal() if tspec.elem_type else "0"

        arr_nm = ctx.declare_local(cpp_name, tspec, out, is_array=True, size_expr=cap_expr)
        sz_nm = ctx.declare_temp(f"{arr_nm}Size", "Integer", out)
        ctx.lexical_scopes[-1][cpp_name] = VarBinding(cpp_name, arr_nm, tspec, size_var_name=sz_nm)

        if init_elems:
            for idx, en in enumerate(init_elems):
                e_expr, _ = self._lower_expr(en, ctx, out)
                out.append(FprgAssign(variable=f"{arr_nm}[{idx}]", expression=e_expr))
            out.append(FprgAssign(variable=sz_nm, expression=str(len(init_elems))))
        elif sized_count_expr is not None and sized_fill_expr is not None:
            out.append(FprgAssign(variable=sz_nm, expression=sized_count_expr))
            kvar = ctx.declare_temp("vecInitIdx", "Integer", out)
            out.append(FprgFor(
                variable=kvar,
                start="0",
                end=f"{sz_nm} - 1",
                direction="inc",
                step="1",
                body=[FprgAssign(variable=f"{arr_nm}[{kvar}]", expression=sized_fill_expr)],
            ))
        else:
            out.append(FprgAssign(variable=sz_nm, expression="0"))

    def _resolve_object_init(self, cname: str, val_node: Any, ctx: FunctionContext, out: List[FprgStmt]) -> str:
        if val_node is None:
            return self._build_ctor_call_expr(cname, [], ctx, out)
        if val_node.type in ("argument_list", "initializer_list"):
            return self._build_ctor_call_expr(cname, list(val_node.named_children), ctx, out)
        expr_str, _ = self._lower_expr(val_node, ctx, out)
        return expr_str

    def _lower_init_value(
        self,
        val_node: Any,
        tspec: CppTypeSpec,
        ctx: FunctionContext,
        out: List[FprgStmt],
    ) -> Tuple[str, CppTypeSpec]:
        if val_node.type in ("argument_list", "initializer_list"):
            if val_node.named_children:
                return self._lower_expr(val_node.named_children[0], ctx, out)
            return tspec.default_literal(), tspec
        return self._lower_expr(val_node, ctx, out)

    def _unwrap_condition(self, cond_node: Any, ctx: FunctionContext, out: List[FprgStmt]) -> Tuple[str, CppTypeSpec]:
        if cond_node is None:
            return "true", CppTypeSpec("scalar", "Boolean")
        if cond_node.type == "condition_clause":
            init = cond_node.child_by_field_name("initializer")
            if init is not None:
                self._lower_stmt(init, ctx, out)
            val = cond_node.child_by_field_name("value")
            if val is not None:
                if val.type == "declaration":
                    self._lower_local_declaration(val, ctx, out)
                    nm = CppAstExtractor(self.warnings)._extract_declarator_name(val.named_children[-1])
                    b = ctx.lookup(nm)
                    if b:
                        cond_s, cond_t = b.flow_name, b.type_spec
                    else:
                        return "true", CppTypeSpec("scalar", "Boolean")
                else:
                    cond_s, cond_t = self._lower_expr(val, ctx, out)
            elif cond_node.named_children:
                cond_s, cond_t = self._lower_expr(cond_node.named_children[-1], ctx, out)
            else:
                return "true", CppTypeSpec("scalar", "Boolean")
        else:
            cond_s, cond_t = self._lower_expr(cond_node, ctx, out)
        if cond_t.kind == "scalar" and cond_t.flow_type == "Integer":
            return f"({cond_s}) <> 0", CppTypeSpec("scalar", "Boolean")
        return cond_s, cond_t

    def _lower_if(self, node: Any, ctx: FunctionContext, out: List[FprgStmt], is_tail_stmt: bool = False) -> None:
        ctx.push_scope()
        cond_str, _ = self._unwrap_condition(node.child_by_field_name("condition"), ctx, out)
        cons_node = node.child_by_field_name("consequence")
        alt_node = node.child_by_field_name("alternative")

        then_stmts: List[FprgStmt] = []
        if cons_node is not None:
            if cons_node.type == "compound_statement":
                ctx.push_scope()
                self._lower_block_children(cons_node.named_children, ctx, then_stmts, is_tail_of_func=is_tail_stmt)
                ctx.pop_scope()
            else:
                self._lower_stmt(cons_node, ctx, then_stmts, is_tail_stmt=is_tail_stmt)

        else_stmts: List[FprgStmt] = []
        if alt_node is not None:
            inner_alt = alt_node.named_children[0] if (alt_node.type == "else_clause" and alt_node.named_children) else alt_node
            if inner_alt.type == "compound_statement":
                ctx.push_scope()
                self._lower_block_children(inner_alt.named_children, ctx, else_stmts, is_tail_of_func=is_tail_stmt)
                ctx.pop_scope()
            else:
                self._lower_stmt(inner_alt, ctx, else_stmts, is_tail_stmt=is_tail_stmt)

        out.append(FprgIf(expression=cond_str, then_branch=then_stmts, else_branch=else_stmts))
        ctx.pop_scope()

    def _lower_while(self, node: Any, ctx: FunctionContext, out: List[FprgStmt]) -> None:
        body_node = node.child_by_field_name("body")
        has_brk, has_cnt, has_ret = self._scan_loop_jumps(body_node)

        lg = LoopGuard()
        if has_brk:
            lg.break_flag = ctx.declare_temp("brkFlag", "Boolean", out)
            out.append(FprgAssign(variable=lg.break_flag, expression="false"))
        if has_cnt:
            lg.continue_flag = ctx.declare_temp("cntFlag", "Boolean", out)

        pre_cond: List[FprgStmt] = []
        cond_str, _ = self._unwrap_condition(node.child_by_field_name("condition"), ctx, pre_cond)
        out.extend(pre_cond)

        guard_terms = [f"({cond_str})"]
        if lg.break_flag:
            guard_terms.append(f"NOT {lg.break_flag}")
        if has_ret and ctx.ret_flag:
            guard_terms.append(f"NOT {ctx.ret_flag}")

        w_body: List[FprgStmt] = []
        if lg.continue_flag:
            w_body.append(FprgAssign(variable=lg.continue_flag, expression="false"))

        ctx.loop_stack.append(lg)
        ctx.push_scope()
        if body_node is not None:
            if body_node.type == "compound_statement":
                self._lower_block_children(body_node.named_children, ctx, w_body, is_tail_of_func=False)
            else:
                self._lower_stmt(body_node, ctx, w_body, is_tail_stmt=False)
        ctx.pop_scope()
        ctx.loop_stack.pop()

        w_body.extend(st for st in pre_cond if not isinstance(st, FprgDeclare))
        out.append(FprgWhile(expression=" AND ".join(guard_terms), body=w_body))

    def _lower_do_while(self, node: Any, ctx: FunctionContext, out: List[FprgStmt]) -> None:
        body_node = node.child_by_field_name("body")
        cond_node = node.child_by_field_name("condition")
        has_brk, has_cnt, has_ret = self._scan_loop_jumps(body_node)

        lg = LoopGuard()
        if has_brk:
            lg.break_flag = ctx.declare_temp("brkFlag", "Boolean", out)
            out.append(FprgAssign(variable=lg.break_flag, expression="false"))
        if has_cnt:
            lg.continue_flag = ctx.declare_temp("cntFlag", "Boolean", out)

        d_body: List[FprgStmt] = []
        if lg.continue_flag:
            d_body.append(FprgAssign(variable=lg.continue_flag, expression="false"))

        ctx.loop_stack.append(lg)
        ctx.push_scope()
        if body_node is not None:
            if body_node.type == "compound_statement":
                self._lower_block_children(body_node.named_children, ctx, d_body, is_tail_of_func=False)
            else:
                self._lower_stmt(body_node, ctx, d_body, is_tail_stmt=False)
        ctx.pop_scope()
        ctx.loop_stack.pop()

        cond_pre: List[FprgStmt] = []
        cond_str, _ = self._unwrap_condition(cond_node, ctx, cond_pre)
        for st in cond_pre:
            if isinstance(st, FprgDeclare):
                out.append(st)
            else:
                d_body.append(st)

        guard_terms = [f"({cond_str})"]
        if lg.break_flag:
            guard_terms.append(f"NOT {lg.break_flag}")
        if has_ret and ctx.ret_flag:
            guard_terms.append(f"NOT {ctx.ret_flag}")

        out.append(FprgDo(expression=" AND ".join(guard_terms), body=d_body))

    def _lower_for(self, node: Any, ctx: FunctionContext, out: List[FprgStmt]) -> None:
        ctx.push_scope()
        init_node = node.child_by_field_name("initializer")
        cond_node = node.child_by_field_name("condition")
        upd_node = node.child_by_field_name("update")
        body_node = node.child_by_field_name("body")

        has_brk, has_cnt, has_ret = self._scan_loop_jumps(body_node)
        if not (has_brk or has_cnt or has_ret):
            native = self._try_build_native_for(init_node, cond_node, upd_node, body_node, ctx, out)
            if native is not None:
                out.append(native)
                ctx.pop_scope()
                return

        if init_node is not None:
            if init_node.type == "declaration":
                self._lower_local_declaration(init_node, ctx, out)
            else:
                self._lower_expr_stmt(init_node, ctx, out)

        lg = LoopGuard()
        if has_brk:
            lg.break_flag = ctx.declare_temp("brkFlag", "Boolean", out)
            out.append(FprgAssign(variable=lg.break_flag, expression="false"))
        if has_cnt:
            lg.continue_flag = ctx.declare_temp("cntFlag", "Boolean", out)

        cond_str = "true"
        if cond_node is not None:
            cond_str, _ = self._lower_expr(cond_node, ctx, out)

        guard_terms = [f"({cond_str})"] if cond_str != "true" else ["true"]
        if lg.break_flag:
            guard_terms = [t for t in guard_terms if t != "true"] + [f"NOT {lg.break_flag}"]
        if has_ret and ctx.ret_flag:
            guard_terms = [t for t in guard_terms if t != "true"] + [f"NOT {ctx.ret_flag}"]

        w_body: List[FprgStmt] = []
        if lg.continue_flag:
            w_body.append(FprgAssign(variable=lg.continue_flag, expression="false"))

        ctx.loop_stack.append(lg)
        if body_node is not None:
            if body_node.type == "compound_statement":
                self._lower_block_children(body_node.named_children, ctx, w_body, is_tail_of_func=False)
            else:
                self._lower_stmt(body_node, ctx, w_body, is_tail_stmt=False)
        ctx.loop_stack.pop()

        if upd_node is not None:
            upd_stmts: List[FprgStmt] = []
            self._lower_expr_stmt(upd_node, ctx, upd_stmts)
            upd_guards: List[str] = []
            if lg.break_flag:
                upd_guards.append(f"NOT {lg.break_flag}")
            if has_ret and ctx.ret_flag:
                upd_guards.append(f"NOT {ctx.ret_flag}")
            if upd_guards:
                w_body.append(FprgIf(expression=" AND ".join(upd_guards), then_branch=upd_stmts, else_branch=[]))
            else:
                w_body.extend(upd_stmts)

        out.append(FprgWhile(expression=" AND ".join(guard_terms), body=w_body))
        ctx.pop_scope()

    def _try_build_native_for(
        self,
        init_node: Any,
        cond_node: Any,
        upd_node: Any,
        body_node: Any,
        ctx: FunctionContext,
        out: List[FprgStmt],
    ) -> Optional[FprgFor]:
        if init_node is None or cond_node is None or upd_node is None or cond_node.type != "binary_expression":
            return None

        loop_cpp_var = ""
        loop_flow_var = ""
        start_expr = ""
        if init_node.type == "declaration":
            decls = [c for c in init_node.named_children if c.type == "init_declarator"]
            if len(decls) != 1:
                return None
            d = decls[0]
            tspec = CppAstExtractor(self.warnings).extract_type(
                init_node.child_by_field_name("type"), d.child_by_field_name("declarator")
            )
            if tspec.flow_type != "Integer":
                return None
            loop_cpp_var = node_text(d.child_by_field_name("declarator")).strip()
            pre_s: List[FprgStmt] = []
            start_expr, _ = self._lower_expr(d.child_by_field_name("value"), ctx, pre_s)
            if pre_s:
                return None
        elif init_node.type == "assignment_expression":
            lhs = node_text(init_node.child_by_field_name("left")).strip()
            b = ctx.lookup(lhs)
            if b is None or b.type_spec.flow_type != "Integer":
                return None
            loop_cpp_var = lhs
            loop_flow_var = b.flow_name
            pre_s = []
            start_expr, _ = self._lower_expr(init_node.child_by_field_name("right"), ctx, pre_s)
            if pre_s:
                return None
        else:
            return None

        c_left = node_text(cond_node.child_by_field_name("left")).strip()
        c_op = self._binary_op_str(cond_node)
        c_right_node = cond_node.child_by_field_name("right")
        if c_left != loop_cpp_var or c_op not in ("<", "<=", ">", ">="):
            return None

        direction = ""
        step_expr = "1"
        if upd_node.type == "update_expression":
            if node_text(upd_node.child_by_field_name("argument")).strip() != loop_cpp_var:
                return None
            direction = "inc" if "++" in node_text(upd_node) else "dec"
        elif upd_node.type == "assignment_expression":
            ulhs = node_text(upd_node.child_by_field_name("left")).strip()
            uop = self._assign_op_str(upd_node)
            if ulhs != loop_cpp_var or uop not in ("+=", "-="):
                return None
            direction = "inc" if uop == "+=" else "dec"
            pre_u: List[FprgStmt] = []
            step_expr, _ = self._lower_expr(upd_node.child_by_field_name("right"), ctx, pre_u)
            if pre_u:
                return None
        else:
            return None

        if (direction == "inc" and c_op not in ("<", "<=")) or (direction == "dec" and c_op not in (">", ">=")):
            return None

        if not loop_flow_var:
            int_spec = CppTypeSpec(kind="scalar", flow_type="Integer")
            loop_flow_var = ctx.declare_local(loop_cpp_var, int_spec, out, reuse_if_compatible=True)
            ctx.lexical_scopes[-1][loop_cpp_var] = VarBinding(loop_cpp_var, loop_flow_var, int_spec)

        bound_expr, _ = self._lower_expr(c_right_node, ctx, out)
        if c_op == "<":
            end_expr = str(int(bound_expr) - 1) if bound_expr.isdigit() else f"({bound_expr}) - 1"
        elif c_op == ">":
            end_expr = str(int(bound_expr) + 1) if bound_expr.isdigit() else f"({bound_expr}) + 1"
        else:
            end_expr = bound_expr

        f_body: List[FprgStmt] = []
        if body_node is not None:
            if body_node.type == "compound_statement":
                self._lower_block_children(body_node.named_children, ctx, f_body, is_tail_of_func=False)
            else:
                self._lower_stmt(body_node, ctx, f_body, is_tail_stmt=False)

        return FprgFor(variable=loop_flow_var, start=start_expr, end=end_expr, direction=direction, step=step_expr, body=f_body)

    def _emit_indexed_loop(
        self,
        body_node: Any,
        ctx: FunctionContext,
        out: List[FprgStmt],
        idx_var: str,
        end_expr: str,
        per_iter_assigns: List[FprgStmt],
        write_back_stmts: List[FprgStmt],
        treat_return_as_continue: bool = False,
    ) -> None:
        has_brk, has_cnt, has_ret = self._scan_loop_jumps(
            body_node, treat_return_as_continue=treat_return_as_continue
        )
        prev_lam_ret = ctx.lambda_return_as_continue
        ctx.lambda_return_as_continue = treat_return_as_continue
        try:
            if not (has_brk or has_cnt or has_ret):
                loop_body: List[FprgStmt] = list(per_iter_assigns)
                if body_node is not None:
                    if body_node.type == "compound_statement":
                        self._lower_block_children(body_node.named_children, ctx, loop_body, is_tail_of_func=False)
                    else:
                        self._lower_stmt(body_node, ctx, loop_body, is_tail_stmt=False)
                loop_body.extend(write_back_stmts)
                out.append(FprgFor(variable=idx_var, start="0", end=end_expr, direction="inc", step="1", body=loop_body))
            else:
                out.append(FprgAssign(variable=idx_var, expression="0"))
                lg = LoopGuard()
                if has_brk:
                    lg.break_flag = ctx.declare_temp("brkFlag", "Boolean", out)
                    out.append(FprgAssign(variable=lg.break_flag, expression="false"))
                if has_cnt:
                    lg.continue_flag = ctx.declare_temp("cntFlag", "Boolean", out)
                guards = [f"({idx_var} <= ({end_expr}))"]
                if lg.break_flag:
                    guards.append(f"NOT {lg.break_flag}")
                if has_ret and ctx.ret_flag:
                    guards.append(f"NOT {ctx.ret_flag}")
                w_body: List[FprgStmt] = []
                if lg.continue_flag:
                    w_body.append(FprgAssign(variable=lg.continue_flag, expression="false"))
                w_body.extend(per_iter_assigns)
                ctx.loop_stack.append(lg)
                if body_node is not None:
                    if body_node.type == "compound_statement":
                        self._lower_block_children(body_node.named_children, ctx, w_body, is_tail_of_func=False)
                    else:
                        self._lower_stmt(body_node, ctx, w_body, is_tail_stmt=False)
                ctx.loop_stack.pop()
                if write_back_stmts:
                    wb_guards: List[str] = []
                    if lg.break_flag:
                        wb_guards.append(f"NOT {lg.break_flag}")
                    if has_ret and ctx.ret_flag:
                        wb_guards.append(f"NOT {ctx.ret_flag}")
                    if wb_guards:
                        w_body.append(FprgIf(expression=" AND ".join(wb_guards), then_branch=list(write_back_stmts), else_branch=[]))
                    else:
                        w_body.extend(write_back_stmts)
                upd_g = ([f"NOT {lg.break_flag}"] if lg.break_flag else []) + ([f"NOT {ctx.ret_flag}"] if (has_ret and ctx.ret_flag) else [])
                inc_st = [FprgAssign(variable=idx_var, expression=f"{idx_var} + 1")]
                if upd_g:
                    w_body.append(FprgIf(expression=" AND ".join(upd_g), then_branch=inc_st, else_branch=[]))
                else:
                    w_body.extend(inc_st)
                out.append(FprgWhile(expression=" AND ".join(guards), body=w_body))
        finally:
            ctx.lambda_return_as_continue = prev_lam_ret

    def _lower_range_for(self, node: Any, ctx: FunctionContext, out: List[FprgStmt]) -> None:
        ctx.push_scope()
        init_node = node.child_by_field_name("initializer")
        if init_node is not None:
            self._lower_stmt(init_node, ctx, out)

        type_node = node.child_by_field_name("type")
        decl_node = node.child_by_field_name("declarator")
        right_node = node.child_by_field_name("right")
        body_node = node.child_by_field_name("body")

        extractor = CppAstExtractor(self.warnings)
        extractor.known_classes = set(self.unit.classes.keys())
        is_const = any(c.type == "type_qualifier" and "const" in node_text(c) for c in node.named_children)
        is_ref = extractor._contains_type(decl_node, "reference_declarator")

        # Resolve the range target BEFORE extracting declarator type so map pair
        # declarations like `for (const std::pair<const K, V>& p : mp)` do not error.
        target_kind = ""
        r_bind: Optional[VarBinding] = None
        str_var = ""
        str_write_back_target: Optional[str] = None
        init_list_arr = ""
        init_list_elem_spec: Optional[CppTypeSpec] = None
        end_expr = ""

        if right_node is not None and right_node.type == "initializer_list":
            elems = list(right_node.named_children)
            if not elems:
                ctx.pop_scope()
                return
            first_expr, first_spec = self._lower_expr(elems[0], ctx, out)
            init_list_elem_spec = first_spec
            init_list_arr = ctx.declare_temp("rangeArr", first_spec.flow_type, out, is_array=True, size_expr=str(len(elems)))
            out.append(FprgAssign(variable=f"{init_list_arr}[0]", expression=first_expr))
            for i_idx, el_n in enumerate(elems[1:], start=1):
                el_e, _ = self._lower_expr(el_n, ctx, out)
                out.append(FprgAssign(variable=f"{init_list_arr}[{i_idx}]", expression=el_e))
            end_expr = str(len(elems) - 1)
            target_kind = "init_list"
        elif right_node is not None:
            r_name = node_text(right_node).strip()
            r_bind = ctx.lookup(r_name) if right_node.type == "identifier" else None
            if r_bind is not None and r_bind.type_spec.kind == "vector":
                sz_expr = f"{r_bind.size_var_name}[0]" if r_bind.size_is_ref_array else r_bind.size_var_name
                end_expr = f"{sz_expr} - 1"
                target_kind = "vector"
            elif r_bind is not None and r_bind.type_spec.kind == "array":
                end_expr = f"Size({r_bind.flow_name}) - 1"
                target_kind = "array"
            elif r_bind is not None and r_bind.type_spec.kind == "map":
                sz_expr = f"{r_bind.size_var_name}[0]" if r_bind.size_is_ref_array else r_bind.size_var_name
                end_expr = f"{sz_expr} - 1"
                target_kind = "map"
            elif r_bind is not None and r_bind.type_spec.kind == "scalar" and r_bind.type_spec.flow_type == "String":
                str_var = r_bind.flow_name
                str_write_back_target = r_bind.flow_name
                end_expr = f"Len({str_var}) - 1"
                target_kind = "string"
            else:
                r_expr, r_spec = self._lower_expr(right_node, ctx, out)
                if r_spec.kind == "scalar" and r_spec.flow_type == "String":
                    if right_node.type == "identifier" or right_node.type == "field_expression":
                        str_var = r_expr
                        str_write_back_target = r_expr
                    else:
                        str_var = ctx.declare_temp("rangeStr", "String", out)
                        out.append(FprgAssign(variable=str_var, expression=r_expr))
                    end_expr = f"Len({str_var}) - 1"
                    target_kind = "string"

        if not target_kind:
            self.warnings.error(
                f"Range-based for container '{node_text(right_node).strip()}' is not supported yet.",
                node,
            )
            ctx.pop_scope()
            return

        idx_var = ctx.declare_temp("idx", "Integer", out)
        per_iter: List[FprgStmt] = []
        write_back_stmts: List[FprgStmt] = []

        if target_kind == "map" and r_bind is not None:
            key_spec = r_bind.type_spec.key_type or CppTypeSpec("scalar", "Integer")
            val_spec = r_bind.type_spec.val_type or CppTypeSpec("scalar", "Integer")
            sb_node = decl_node
            if sb_node is not None and sb_node.type == "reference_declarator":
                sb_node = next((c for c in sb_node.named_children if c.type == "structured_binding_declarator"), None)
            elif sb_node is not None and sb_node.type != "structured_binding_declarator":
                sb_node = extractor._find_first_of_type(sb_node, "structured_binding_declarator")

            if sb_node is not None:
                id_nodes = [c for c in sb_node.named_children if c.type == "identifier"]
                if len(id_nodes) != 2:
                    self.warnings.error(
                        f"Map structured binding requires exactly 2 identifiers, got {len(id_nodes)}.",
                        sb_node,
                    )
                    ctx.pop_scope()
                    return
                k_cpp = node_text(id_nodes[0]).strip()
                v_cpp = node_text(id_nodes[1]).strip()
                k_flow = ctx.declare_local(k_cpp, key_spec, out, reuse_if_compatible=True)
                v_flow = ctx.declare_local(v_cpp, val_spec, out, reuse_if_compatible=True)
                ctx.lexical_scopes[-1][k_cpp] = VarBinding(k_cpp, k_flow, key_spec)
                ctx.lexical_scopes[-1][v_cpp] = VarBinding(v_cpp, v_flow, val_spec)
                per_iter.append(FprgAssign(variable=k_flow, expression=f"{r_bind.flow_name}[{idx_var}]"))
                per_iter.append(FprgAssign(variable=v_flow, expression=f"{r_bind.val_array_name}[{idx_var}]"))
                if is_ref and not is_const:
                    write_back_stmts.append(FprgAssign(variable=f"{r_bind.val_array_name}[{idx_var}]", expression=v_flow))
            else:
                extractor.extract_type(type_node, decl_node, is_const=is_const, allow_pair=True)
                pair_cpp = extractor._extract_declarator_name(decl_node)
                p_first = ctx.declare_local(f"{pair_cpp}First", key_spec, out, reuse_if_compatible=True)
                p_second = ctx.declare_local(f"{pair_cpp}Second", val_spec, out, reuse_if_compatible=True)
                pair_spec = CppTypeSpec(
                    kind="pair",
                    flow_type=val_spec.flow_type,
                    key_type=key_spec,
                    val_type=val_spec,
                    is_ref=is_ref,
                    is_const=is_const,
                )
                ctx.lexical_scopes[-1][pair_cpp] = VarBinding(pair_cpp, p_first, pair_spec, val_var_name=p_second)
                per_iter.append(FprgAssign(variable=p_first, expression=f"{r_bind.flow_name}[{idx_var}]"))
                per_iter.append(FprgAssign(variable=p_second, expression=f"{r_bind.val_array_name}[{idx_var}]"))
                if is_ref and not is_const:
                    write_back_stmts.append(FprgAssign(variable=f"{r_bind.val_array_name}[{idx_var}]", expression=p_second))

        elif target_kind == "string":
            elem_cpp_name = extractor._extract_declarator_name(decl_node)
            elem_spec = CppTypeSpec(kind="scalar", flow_type="String", is_ref=is_ref, is_const=is_const)
            elem_flow = ctx.declare_local(elem_cpp_name, elem_spec, out, reuse_if_compatible=True)
            ctx.lexical_scopes[-1][elem_cpp_name] = VarBinding(elem_cpp_name, elem_flow, elem_spec)
            per_iter.append(FprgAssign(variable=elem_flow, expression=f"Char({str_var}, {idx_var})"))
            if is_ref and not is_const and str_write_back_target:
                self.need_str_set_char = True
                write_back_stmts.append(
                    FprgAssign(
                        variable=str_write_back_target,
                        expression=f"{self.str_set_char_name}({str_write_back_target}, {idx_var}, {elem_flow})",
                    )
                )

        else:
            # vector, array, or init_list
            elem_cpp_name = extractor._extract_declarator_name(decl_node)
            if target_kind == "init_list" and init_list_elem_spec is not None:
                base_elem = init_list_elem_spec
                arr_name = init_list_arr
            elif r_bind is not None:
                base_elem = r_bind.type_spec.elem_type or CppTypeSpec("scalar", r_bind.type_spec.flow_type)
                arr_name = r_bind.flow_name
            else:
                ctx.pop_scope()
                return
            decl_spec = extractor.extract_type(type_node, decl_node, is_const=is_const)
            elem_spec = CppTypeSpec(
                kind=base_elem.kind,
                flow_type=base_elem.flow_type,
                elem_type=base_elem.elem_type,
                class_name=base_elem.class_name,
                is_ref=decl_spec.is_ref,
                is_const=is_const,
            )
            elem_flow = ctx.declare_local(elem_cpp_name, elem_spec, out, reuse_if_compatible=True)
            ctx.lexical_scopes[-1][elem_cpp_name] = VarBinding(elem_cpp_name, elem_flow, elem_spec)
            per_iter.append(FprgAssign(variable=elem_flow, expression=f"{arr_name}[{idx_var}]"))
            if decl_spec.is_ref and not is_const and elem_spec.kind == "scalar" and target_kind != "init_list":
                write_back_stmts.append(FprgAssign(variable=f"{arr_name}[{idx_var}]", expression=elem_flow))

        self._emit_indexed_loop(
            body_node=body_node,
            ctx=ctx,
            out=out,
            idx_var=idx_var,
            end_expr=end_expr,
            per_iter_assigns=per_iter,
            write_back_stmts=write_back_stmts,
        )
        ctx.pop_scope()

    def _resolve_iterator_container(self, iter_node: Any, ctx: FunctionContext) -> Optional[Tuple[str, Optional[VarBinding], str]]:
        """Resolve an iterator begin/cbegin/std::begin/array expression to (kind, binding, raw_arr_name)."""
        if iter_node is None:
            return None
        if iter_node.type == "call_expression":
            fn_n = iter_node.child_by_field_name("function")
            args_n = iter_node.child_by_field_name("arguments")
            if fn_n is not None and fn_n.type == "field_expression":
                mname = node_text(fn_n.child_by_field_name("field")).strip()
                recv = fn_n.child_by_field_name("argument")
                if mname in ("begin", "cbegin") and recv is not None and recv.type == "identifier":
                    b = ctx.lookup(node_text(recv).strip())
                    if b is not None:
                        if b.type_spec.kind in ("vector", "array", "map"):
                            return b.type_spec.kind, b, b.flow_name
                        if b.type_spec.kind == "scalar" and b.type_spec.flow_type == "String":
                            return "string", b, b.flow_name
            elif fn_n is not None:
                fn_base = node_text(fn_n).strip().split("::")[-1].strip()
                if fn_base in ("begin", "cbegin") and args_n is not None and len(args_n.named_children) == 1:
                    arg0 = args_n.named_children[0]
                    if arg0.type == "identifier":
                        b = ctx.lookup(node_text(arg0).strip())
                        if b is not None:
                            if b.type_spec.kind in ("vector", "array", "map"):
                                return b.type_spec.kind, b, b.flow_name
                            if b.type_spec.kind == "scalar" and b.type_spec.flow_type == "String":
                                return "string", b, b.flow_name
        elif iter_node.type == "identifier":
            b = ctx.lookup(node_text(iter_node).strip())
            if b is not None and b.type_spec.kind == "array":
                return "array", b, b.flow_name
        return None

    def _lower_std_for_each(self, call_node: Any, ctx: FunctionContext, out: List[FprgStmt]) -> None:
        fn_node = call_node.child_by_field_name("function")
        fn_base = node_text(fn_node).strip().split("::")[-1].strip()
        args_node = call_node.child_by_field_name("arguments")
        args = list(args_node.named_children) if args_node is not None else []
        if len(args) != 3:
            self.warnings.error(f"std::{fn_base}() requires 3 arguments (begin, end/count, func).", call_node)
            return

        first_arg, second_arg, fn_arg = args[0], args[1], args[2]
        resolved = self._resolve_iterator_container(first_arg, ctx)
        if resolved is None:
            self.warnings.error(
                f"Unsupported range expression '{node_text(first_arg).strip()}' in std::{fn_base}().",
                call_node,
            )
            return
        target_kind, r_bind, arr_or_str = resolved
        if r_bind is None:
            self.warnings.error(f"Could not resolve container for std::{fn_base}().", call_node)
            return

        if fn_base == "for_each_n":
            n_expr, _ = self._lower_expr(second_arg, ctx, out)
            end_expr = f"({n_expr}) - 1"
        else:
            # Verify end iterator matches container (or arr + n)
            if second_arg.type == "binary_expression" and self._binary_op_str(second_arg) == "+" and target_kind == "array":
                lhs_txt = node_text(second_arg.child_by_field_name("left")).strip()
                if lhs_txt == r_bind.cpp_name:
                    n_expr, _ = self._lower_expr(second_arg.child_by_field_name("right"), ctx, out)
                    end_expr = f"({n_expr}) - 1"
                else:
                    self.warnings.error(
                        f"Mismatched end iterator '{node_text(second_arg).strip()}' in std::for_each().",
                        call_node,
                    )
                    return
            else:
                if target_kind == "vector":
                    sz_expr = f"{r_bind.size_var_name}[0]" if r_bind.size_is_ref_array else r_bind.size_var_name
                    end_expr = f"{sz_expr} - 1"
                elif target_kind == "map":
                    sz_expr = f"{r_bind.size_var_name}[0]" if r_bind.size_is_ref_array else r_bind.size_var_name
                    end_expr = f"{sz_expr} - 1"
                elif target_kind == "array":
                    end_expr = f"Size({arr_or_str}) - 1"
                else:
                    end_expr = f"Len({arr_or_str}) - 1"

        idx_var = ctx.declare_temp("idx", "Integer", out)

        if fn_arg.type == "lambda_expression":
            lam_decl = fn_arg.child_by_field_name("declarator")
            lam_body = fn_arg.child_by_field_name("body")
            if fn_arg.child_by_field_name("template_parameters") is not None:
                self.warnings.error("Generic template lambdas are not supported yet in std::for_each().", fn_arg)
                return
            plist = lam_decl.child_by_field_name("parameters") if lam_decl is not None else None
            if plist is None and lam_decl is not None:
                plist = next((c for c in lam_decl.named_children if c.type == "parameter_list"), None)
            param_nodes = [
                c for c in (plist.named_children if plist is not None else [])
                if c.type in ("parameter_declaration", "optional_parameter_declaration")
            ]
            if len(param_nodes) != 1:
                self.warnings.error(
                    f"std::{fn_base}() lambda must take exactly 1 parameter, got {len(param_nodes)}.",
                    fn_arg,
                )
                return
            pnode = param_nodes[0]
            extractor = CppAstExtractor(self.warnings)
            extractor.known_classes = set(self.unit.classes.keys())
            p_const = any(c.type == "type_qualifier" and "const" in node_text(c) for c in pnode.named_children)
            pt_node = pnode.child_by_field_name("type")
            pd_node = pnode.child_by_field_name("declarator")
            p_ref = extractor._contains_type(pd_node, "reference_declarator")
            p_cpp = extractor._extract_declarator_name(pd_node) or "elem"

            ctx.push_scope()
            per_iter: List[FprgStmt] = []
            write_back_stmts: List[FprgStmt] = []
            if target_kind == "map":
                extractor.extract_type(pt_node, pd_node, is_const=p_const, allow_pair=True)
                key_spec = r_bind.type_spec.key_type or CppTypeSpec("scalar", "Integer")
                val_spec = r_bind.type_spec.val_type or CppTypeSpec("scalar", "Integer")
                p_first = ctx.declare_local(f"{p_cpp}First", key_spec, out, reuse_if_compatible=True)
                p_second = ctx.declare_local(f"{p_cpp}Second", val_spec, out, reuse_if_compatible=True)
                pair_spec = CppTypeSpec(
                    kind="pair",
                    flow_type=val_spec.flow_type,
                    key_type=key_spec,
                    val_type=val_spec,
                    is_ref=p_ref,
                    is_const=p_const,
                )
                ctx.lexical_scopes[-1][p_cpp] = VarBinding(p_cpp, p_first, pair_spec, val_var_name=p_second)
                per_iter.append(FprgAssign(variable=p_first, expression=f"{r_bind.flow_name}[{idx_var}]"))
                per_iter.append(FprgAssign(variable=p_second, expression=f"{r_bind.val_array_name}[{idx_var}]"))
                if p_ref and not p_const:
                    write_back_stmts.append(FprgAssign(variable=f"{r_bind.val_array_name}[{idx_var}]", expression=p_second))
            elif target_kind == "string":
                elem_spec = CppTypeSpec(kind="scalar", flow_type="String", is_ref=p_ref, is_const=p_const)
                elem_flow = ctx.declare_local(p_cpp, elem_spec, out, reuse_if_compatible=True)
                ctx.lexical_scopes[-1][p_cpp] = VarBinding(p_cpp, elem_flow, elem_spec)
                per_iter.append(FprgAssign(variable=elem_flow, expression=f"Char({arr_or_str}, {idx_var})"))
                if p_ref and not p_const:
                    self.need_str_set_char = True
                    write_back_stmts.append(
                        FprgAssign(
                            variable=arr_or_str,
                            expression=f"{self.str_set_char_name}({arr_or_str}, {idx_var}, {elem_flow})",
                        )
                    )
            else:
                base_elem = r_bind.type_spec.elem_type or CppTypeSpec("scalar", r_bind.type_spec.flow_type)
                elem_spec = CppTypeSpec(
                    kind=base_elem.kind,
                    flow_type=base_elem.flow_type,
                    elem_type=base_elem.elem_type,
                    class_name=base_elem.class_name,
                    is_ref=p_ref,
                    is_const=p_const,
                )
                elem_flow = ctx.declare_local(p_cpp, elem_spec, out, reuse_if_compatible=True)
                ctx.lexical_scopes[-1][p_cpp] = VarBinding(p_cpp, elem_flow, elem_spec)
                per_iter.append(FprgAssign(variable=elem_flow, expression=f"{arr_or_str}[{idx_var}]"))
                if p_ref and not p_const and elem_spec.kind == "scalar":
                    write_back_stmts.append(FprgAssign(variable=f"{arr_or_str}[{idx_var}]", expression=elem_flow))

            self._emit_indexed_loop(
                body_node=lam_body,
                ctx=ctx,
                out=out,
                idx_var=idx_var,
                end_expr=end_expr,
                per_iter_assigns=per_iter,
                write_back_stmts=write_back_stmts,
                treat_return_as_continue=True,
            )
            ctx.pop_scope()
            return

        if fn_arg.type in ("identifier", "qualified_identifier"):
            fn_raw = node_text(fn_arg).strip().split("::")[-1].strip()
            target_fn = next((f for f in self.unit.free_functions if f.cpp_name == fn_raw), None)
            if target_fn is None:
                self.warnings.error(
                    f"Function '{fn_raw}' passed to std::{fn_base}() was not found in this source unit.",
                    fn_arg,
                )
                return
            if target_kind == "map":
                if len(target_fn.params) == 2:
                    call_args = [f"{r_bind.flow_name}[{idx_var}]", f"{r_bind.val_array_name}[{idx_var}]"]
                else:
                    self.warnings.error(
                        f"Function '{fn_raw}' used with std::{fn_base}() on a map must accept (key, value) parameters.",
                        fn_arg,
                    )
                    return
            elif target_kind == "string":
                call_args = [f"Char({arr_or_str}, {idx_var})"]
            else:
                call_args = [f"{arr_or_str}[{idx_var}]"]
            for req_c in target_fn.needed_classes:
                call_args.extend(self.unit.classes[req_c].store_arg_names())
            out.append(FprgFor(
                variable=idx_var,
                start="0",
                end=end_expr,
                direction="inc",
                step="1",
                body=[FprgCall(expression=f"{target_fn.flow_name}({', '.join(call_args)})")],
            ))
            return

        self.warnings.error(
            f"Unsupported callable '{node_text(fn_arg).strip()}' passed to std::{fn_base}().",
            fn_arg,
        )

    def _lower_switch(self, node: Any, ctx: FunctionContext, out: List[FprgStmt]) -> None:
        ctx.push_scope()
        cond_node = node.child_by_field_name("condition")
        body_node = node.child_by_field_name("body")
        cond_expr, cond_tspec = self._unwrap_condition(cond_node, ctx, out)
        sw_type = cond_tspec.flow_type if cond_tspec.flow_type in FLOWGORITHM_TYPES else "Integer"
        sw_var = ctx.declare_temp("swVal", sw_type, out)
        out.append(FprgAssign(variable=sw_var, expression=cond_expr))

        if body_node is None:
            ctx.pop_scope()
            return

        raw_cases = [c for c in body_node.named_children if c.type == "case_statement"]
        groups: List[Tuple[List[Optional[Any]], List[Any], bool]] = []
        pending_vals: List[Optional[Any]] = []
        can_use_clean_chain = True

        for cs in raw_cases:
            val_node = cs.child_by_field_name("value")
            stmts = [ch for ch in cs.named_children if ch != val_node]
            if len(stmts) == 1 and stmts[0].type == "compound_statement":
                stmts = list(stmts[0].named_children)

            pending_vals.append(val_node)
            if not stmts:
                continue

            has_trailing_break = (stmts[-1].type in ("break_statement", "return_statement"))
            body_wo_break = stmts[:-1] if stmts[-1].type == "break_statement" else stmts
            has_inner_break = any(self._contains_switch_break(s) for s in body_wo_break)
            if has_inner_break or (not has_trailing_break and cs != raw_cases[-1]):
                can_use_clean_chain = False
            groups.append((list(pending_vals), body_wo_break, has_trailing_break))
            pending_vals = []

        if pending_vals:
            groups.append((list(pending_vals), [], True))

        if can_use_clean_chain:
            ctx.switch_break_stack.append(None)
            default_stmts: List[FprgStmt] = []
            cond_branches: List[Tuple[str, List[FprgStmt]]] = []

            for vals, stmts, _ in groups:
                ctx.push_scope()
                branch_ir: List[FprgStmt] = []
                self._lower_block_children(stmts, ctx, branch_ir, is_tail_of_func=False)
                ctx.pop_scope()
                if any(v is None for v in vals):
                    default_stmts = branch_ir
                else:
                    cmp_parts = [f"({sw_var} = {self._lower_expr(v, ctx, out)[0]})" for v in vals if v is not None]
                    cond_branches.append((" OR ".join(cmp_parts), branch_ir))

            chained_else: List[FprgStmt] = default_stmts
            for c_expr, b_stmts in reversed(cond_branches):
                chained_else = [FprgIf(expression=c_expr, then_branch=b_stmts, else_branch=chained_else)]
            out.extend(chained_else)
            ctx.switch_break_stack.pop()
        else:
            sw_match = ctx.declare_temp("swMatch", "Boolean", out)
            sw_brk = ctx.declare_temp("swBreak", "Boolean", out)
            out.append(FprgAssign(variable=sw_match, expression="false"))
            out.append(FprgAssign(variable=sw_brk, expression="false"))
            ctx.switch_break_stack.append(sw_brk)

            for vals, stmts, has_trailing_brk in groups:
                if any(v is None for v in vals):
                    c_guard = f"NOT {sw_brk}"
                else:
                    cmp_parts = [f"({sw_var} = {self._lower_expr(v, ctx, out)[0]})" for v in vals if v is not None]
                    c_guard = f"NOT {sw_brk} AND ({sw_match} OR {' OR '.join(cmp_parts)})"

                ctx.push_scope()
                b_ir: List[FprgStmt] = [FprgAssign(variable=sw_match, expression="true")]
                self._lower_block_children(stmts, ctx, b_ir, is_tail_of_func=False)
                if has_trailing_brk:
                    b_ir.append(FprgAssign(variable=sw_brk, expression="true"))
                ctx.pop_scope()
                out.append(FprgIf(expression=c_guard, then_branch=b_ir, else_branch=[]))

            ctx.switch_break_stack.pop()

        ctx.pop_scope()

    def _lower_return(self, node: Any, ctx: FunctionContext, out: List[FprgStmt], is_tail_stmt: bool = False) -> None:
        if ctx.lambda_return_as_continue:
            if ctx.loop_stack and ctx.loop_stack[-1].continue_flag:
                out.append(FprgAssign(variable=ctx.loop_stack[-1].continue_flag, expression="true"))
            return
        if node.named_children and ctx.ret_var:
            val_expr, _ = self._lower_expr(node.named_children[0], ctx, out)
            out.append(FprgAssign(variable=ctx.ret_var, expression=val_expr))
        if ctx.ret_flag and not is_tail_stmt:
            out.append(FprgAssign(variable=ctx.ret_flag, expression="true"))

    def _lower_expr_stmt(self, expr_node: Any, ctx: FunctionContext, out: List[FprgStmt]) -> None:
        if expr_node is None:
            return
        et = expr_node.type
        if et == "comma_expression":
            for ch in expr_node.named_children:
                self._lower_expr_stmt(ch, ctx, out)
            return

        if et == "binary_expression":
            op = self._binary_op_str(expr_node)
            if op == "<<":
                chain = self._flatten_stream_chain(expr_node, "<<")
                if node_text(chain[0]).strip() in ("cout", "std::cout", "cerr", "std::cerr", "clog", "std::clog"):
                    self._emit_cout_chain(chain[1:], ctx, out)
                    return
            elif op == ">>":
                chain = self._flatten_stream_chain(expr_node, ">>")
                if node_text(chain[0]).strip() in ("cin", "std::cin"):
                    for target_n in chain[1:]:
                        lval, _ = self._lower_lvalue(target_n, ctx, out)
                        out.append(FprgInput(variable=lval))
                    return

        if et == "call_expression":
            fn_txt = node_text(expr_node.child_by_field_name("function")).strip()
            fn_base = fn_txt.split("::")[-1].strip()
            if fn_base in ("for_each", "for_each_n"):
                self._lower_std_for_each(expr_node, ctx, out)
                return
            if fn_txt in ("getline", "std::getline"):
                args_n = expr_node.child_by_field_name("arguments")
                if args_n and len(args_n.named_children) >= 2:
                    lval, _ = self._lower_lvalue(args_n.named_children[1], ctx, out)
                    out.append(FprgInput(variable=lval))
                    return
            if fn_txt in ("cin.ignore", "std::cin.ignore"):
                return
            self._lower_call_stmt(expr_node, ctx, out)
            return

        if et == "assignment_expression":
            lhs_node = expr_node.child_by_field_name("left")
            rhs_node = expr_node.child_by_field_name("right")
            op = self._assign_op_str(expr_node)
            if op == "=":
                if lhs_node is not None and lhs_node.type == "subscript_expression":
                    arg_n = lhs_node.child_by_field_name("argument")
                    if arg_n is not None and arg_n.type == "identifier":
                        mb = ctx.lookup(node_text(arg_n).strip())
                        if mb is not None and mb.type_spec.kind == "map":
                            k_expr = self._extract_subscript_index(lhs_node, ctx, out)
                            rval, _ = self._lower_expr(rhs_node, ctx, out)
                            kt = mb.type_spec.key_type.flow_type if mb.type_spec.key_type else "Integer"
                            vt = mb.type_spec.val_type.flow_type if mb.type_spec.val_type else "Integer"
                            sz_lval = f"{mb.size_var_name}[0]" if mb.size_is_ref_array else mb.size_var_name
                            set_fn = self._get_map_set_helper(kt, vt, mb.type_spec.is_ordered_map)
                            out.append(FprgAssign(
                                variable=sz_lval,
                                expression=f"{set_fn}({mb.flow_name}, {mb.val_array_name}, {sz_lval}, {k_expr}, {rval})",
                            ))
                            return
                if lhs_node is not None and lhs_node.type == "call_expression":
                    fn_l = lhs_node.child_by_field_name("function")
                    if fn_l is not None and fn_l.type == "field_expression":
                        recv_l = fn_l.child_by_field_name("argument")
                        m_l = node_text(fn_l.child_by_field_name("field")).strip()
                        if m_l == "at" and recv_l is not None and recv_l.type == "identifier":
                            mb = ctx.lookup(node_text(recv_l).strip())
                            if mb is not None and mb.type_spec.kind == "map":
                                args_l = lhs_node.child_by_field_name("arguments")
                                if args_l is not None and args_l.named_children:
                                    k_expr, _ = self._lower_expr(args_l.named_children[0], ctx, out)
                                    rval, _ = self._lower_expr(rhs_node, ctx, out)
                                    kt = mb.type_spec.key_type.flow_type if mb.type_spec.key_type else "Integer"
                                    vt = mb.type_spec.val_type.flow_type if mb.type_spec.val_type else "Integer"
                                    sz_lval = f"{mb.size_var_name}[0]" if mb.size_is_ref_array else mb.size_var_name
                                    set_fn = self._get_map_set_helper(kt, vt, mb.type_spec.is_ordered_map)
                                    out.append(FprgAssign(
                                        variable=sz_lval,
                                        expression=f"{set_fn}({mb.flow_name}, {mb.val_array_name}, {sz_lval}, {k_expr}, {rval})",
                                    ))
                                    return
            lval, lspec = self._lower_lvalue(lhs_node, ctx, out)
            rval, rspec = self._lower_expr(rhs_node, ctx, out)
            if op == "=":
                out.append(FprgAssign(variable=lval, expression=rval))
            else:
                base_op = op[:-1]
                if base_op == "+" and (lspec.flow_type == "String" or rspec.flow_type == "String"):
                    comb = f"{lval} & ({rval})"
                elif base_op == "%":
                    comb = f"({lval}) MOD ({rval})"
                elif base_op == "/" and lspec.flow_type == "Integer" and rspec.flow_type == "Integer":
                    comb = f"Int(({lval}) / ({rval}))"
                elif base_op in ("+", "-", "*", "/"):
                    comb = f"{lval} {base_op} ({rval})"
                else:
                    self.warnings.error(f"Bitwise compound assignment '{op}' is not supported yet in Flowgorithm.", expr_node)
                    comb = rval
                out.append(FprgAssign(variable=lval, expression=comb))
            return

        if et == "update_expression":
            arg_n = expr_node.child_by_field_name("argument")
            lval, _ = self._lower_lvalue(arg_n, ctx, out)
            delta = "+" if "++" in node_text(expr_node) else "-"
            out.append(FprgAssign(variable=lval, expression=f"{lval} {delta} 1"))
            return

        self._lower_expr(expr_node, ctx, out)

    def _emit_cout_chain(self, items: List[Any], ctx: FunctionContext, out: List[FprgStmt]) -> None:
        buf: List[str] = []

        def flush(newline: bool) -> None:
            nonlocal buf
            out.append(FprgOutput(expression=(" & ".join(buf) if buf else '""'), newline=newline))
            buf = []

        for item in items:
            raw = node_text(item).strip()
            if raw in ("endl", "std::endl", "flush", "std::flush"):
                flush(newline=raw.endswith("endl"))
                continue
            manip_base = raw.split("(", 1)[0].split("::")[-1].strip()
            if manip_base in UNSUPPORTED_STREAM_MANIPULATORS:
                self.warnings.error(f"Stream manipulator '{raw}' is not supported yet in Flowgorithm.", item)
                continue
            if item.type == "char_literal":
                ch_val = decode_cpp_escapes(raw[1:-1])
                if ch_val == "\n":
                    flush(newline=True)
                elif ch_val:
                    buf.append(python_str_to_flowgorithm_expr(ch_val))
                continue
            if item.type in ("string_literal", "concatenated_string", "raw_string_literal"):
                s_val = self._extract_cpp_string_value(item)
                if "\n" in s_val:
                    segments = s_val.split("\n")
                    for seg in segments[:-1]:
                        if seg:
                            buf.append(python_str_to_flowgorithm_expr(seg))
                        flush(newline=True)
                    if segments[-1]:
                        buf.append(python_str_to_flowgorithm_expr(segments[-1]))
                elif s_val != "":
                    buf.append(python_str_to_flowgorithm_expr(s_val))
                continue

            e_str, _ = self._lower_expr(item, ctx, out)
            if any(op in e_str for op in (" + ", " - ", " = ", " <> ", " AND ", " OR ", "<", ">")):
                e_str = f"({e_str})"
            buf.append(e_str)

        if buf:
            flush(newline=False)

    def _lower_lvalue(self, node: Any, ctx: FunctionContext, pre: List[FprgStmt]) -> Tuple[str, CppTypeSpec]:
        if node.type == "parenthesized_expression" and node.named_children:
            return self._lower_lvalue(node.named_children[0], ctx, pre)

        if node.type in ("identifier", "field_identifier"):
            nm = node_text(node).strip()
            b = ctx.lookup(nm)
            if b is not None:
                return b.flow_name, b.type_spec
            if ctx.current_class is not None:
                fld = ctx.current_class.get_field(nm)
                if fld is not None:
                    if fld.is_static:
                        return f"{ctx.current_class.static_array_names[nm]}[0]", fld.type_spec
                    return f"{ctx.current_class.field_array_names[nm]}[{ctx.self_id_var}]", fld.type_spec
            return to_camel_identifier(nm), CppTypeSpec("scalar", "Integer")

        if node.type == "qualified_identifier":
            txt = node_text(node).strip()
            if "::" in txt:
                cls_nm, member = txt.split("::", 1)
                if cls_nm in self.unit.classes:
                    fld = self.unit.classes[cls_nm].get_field(member)
                    if fld is not None and fld.is_static:
                        return f"{self.unit.classes[cls_nm].static_array_names[member]}[0]", fld.type_spec

        if node.type == "subscript_expression":
            arg_n = node.child_by_field_name("argument")
            idx_expr = self._extract_subscript_index(node, ctx, pre)
            base_lval, base_spec = self._lower_lvalue(arg_n, ctx, pre)
            if base_spec.kind == "map":
                mb = ctx.lookup(node_text(arg_n).strip()) if arg_n.type == "identifier" else None
                if mb is not None and mb.type_spec.kind == "map":
                    key_spec = mb.type_spec.key_type or CppTypeSpec("scalar", "Integer")
                    val_spec = mb.type_spec.val_type or CppTypeSpec("scalar", "Integer")
                    kt, vt = key_spec.flow_type, val_spec.flow_type
                    sz_lval = f"{mb.size_var_name}[0]" if mb.size_is_ref_array else mb.size_var_name
                    self.needed_map_find.add(kt)
                    find_fn = self.map_find_names[kt]
                    set_fn = self._get_map_set_helper(kt, vt, mb.type_spec.is_ordered_map)
                    k_tmp = ctx.declare_temp("mapKey", kt, pre)
                    pre.append(FprgAssign(variable=k_tmp, expression=idx_expr))
                    idx_tmp = ctx.declare_temp("mapIdx", "Integer", pre)
                    pre.append(FprgAssign(variable=idx_tmp, expression=f"{find_fn}({mb.flow_name}, {sz_lval}, {k_tmp})"))
                    pre.append(FprgIf(
                        expression=f"{idx_tmp} = -1",
                        then_branch=[
                            FprgAssign(
                                variable=sz_lval,
                                expression=f"{set_fn}({mb.flow_name}, {mb.val_array_name}, {sz_lval}, {k_tmp}, {val_spec.default_literal()})",
                            ),
                            FprgAssign(
                                variable=idx_tmp,
                                expression=f"{find_fn}({mb.flow_name}, {sz_lval}, {k_tmp})",
                            ),
                        ],
                        else_branch=[],
                    ))
                    return f"{mb.val_array_name}[{idx_tmp}]", val_spec
            if base_spec.kind not in ("array", "vector"):
                self.warnings.error(
                    f"Subscript assignment on non-indexable type '{base_spec.kind}' is not supported yet.",
                    node,
                )
                return base_lval, base_spec
            elem_spec = base_spec.elem_type or CppTypeSpec("scalar", base_spec.flow_type)
            return f"{base_lval}[{idx_expr}]", elem_spec

        if node.type == "field_expression":
            arg_n = node.child_by_field_name("argument")
            fname = node_text(node.child_by_field_name("field")).strip()
            if node_text(arg_n).strip() == "this" and ctx.current_class is not None:
                fld = ctx.current_class.get_field(fname)
                if fld is not None:
                    if fld.is_static:
                        return f"{ctx.current_class.static_array_names[fname]}[0]", fld.type_spec
                    return f"{ctx.current_class.field_array_names[fname]}[{ctx.self_id_var}]", fld.type_spec

            # Unwrap (*it).first / (*it).second for map iterators
            unwrapped = arg_n
            while unwrapped is not None and unwrapped.type == "parenthesized_expression" and unwrapped.named_children:
                unwrapped = unwrapped.named_children[0]
            if unwrapped is not None and unwrapped.type == "pointer_expression" and unwrapped.named_children:
                op_txt = node_text(unwrapped).strip()
                if op_txt.startswith("*"):
                    inner = unwrapped.named_children[-1]
                    while inner.type == "parenthesized_expression" and inner.named_children:
                        inner = inner.named_children[0]
                    inner_expr, inner_spec = self._lower_expr(inner, ctx, pre)
                    if inner_spec.kind == "map_iter" and inner_spec.iter_target:
                        mb = ctx.lookup(inner_spec.iter_target)
                        if mb is not None and fname in ("first", "second"):
                            k_sp = mb.type_spec.key_type or CppTypeSpec("scalar", "Integer")
                            v_sp = mb.type_spec.val_type or CppTypeSpec("scalar", "Integer")
                            if fname == "first":
                                return f"{mb.flow_name}[{inner_expr}]", k_sp
                            return f"{mb.val_array_name}[{inner_expr}]", v_sp

            obj_expr, obj_spec = self._lower_expr(arg_n, ctx, pre)
            if obj_spec.kind == "map_iter" and obj_spec.iter_target:
                mb = ctx.lookup(obj_spec.iter_target)
                if mb is not None and fname in ("first", "second"):
                    k_sp = mb.type_spec.key_type or CppTypeSpec("scalar", "Integer")
                    v_sp = mb.type_spec.val_type or CppTypeSpec("scalar", "Integer")
                    if fname == "first":
                        return f"{mb.flow_name}[{obj_expr}]", k_sp
                    return f"{mb.val_array_name}[{obj_expr}]", v_sp
            if obj_spec.kind == "pair" and arg_n.type == "identifier":
                pb = ctx.lookup(node_text(arg_n).strip())
                if pb is not None and fname in ("first", "second"):
                    k_sp = pb.type_spec.key_type or CppTypeSpec("scalar", "Integer")
                    v_sp = pb.type_spec.val_type or CppTypeSpec("scalar", "Integer")
                    if fname == "first":
                        return pb.flow_name, k_sp
                    return pb.val_var_name, v_sp
            if obj_spec.class_name and obj_spec.class_name in self.unit.classes:
                cdef = self.unit.classes[obj_spec.class_name]
                fld = cdef.get_field(fname)
                if fld is not None:
                    if fld.access != "public" and (ctx.current_class is None or ctx.current_class.name != cdef.name):
                        self.warnings.warn(
                            f"Direct access to {fld.access} member '{cdef.name}::{fname}' (Flowgorithm erases access modifiers).",
                            node,
                        )
                    if fld.is_static:
                        return f"{cdef.static_array_names[fname]}[0]", fld.type_spec
                    return f"{cdef.field_array_names[fname]}[{obj_expr}]", fld.type_spec
            self.warnings.error(
                f"Unsupported member access '{node_text(node).strip()}'.",
                node,
            )
            return "0", CppTypeSpec("scalar", "Integer")

        return self._lower_expr(node, ctx, pre)

    def _lower_expr(self, node: Any, ctx: FunctionContext, pre: List[FprgStmt]) -> Tuple[str, CppTypeSpec]:
        if node is None:
            return "0", CppTypeSpec("scalar", "Integer")
        nt = node.type
        raw = node_text(node).strip()

        if nt == "parenthesized_expression" and node.named_children:
            inner_s, inner_t = self._lower_expr(node.named_children[0], ctx, pre)
            return f"({inner_s})", inner_t

        if nt == "number_literal":
            cleaned = re.sub(r"[uUlLfF]+$", "", raw).replace("'", "")
            if cleaned.lower().startswith("0x"):
                return str(int(cleaned, 16)), CppTypeSpec("scalar", "Integer")
            if cleaned.lower().startswith("0b"):
                return str(int(cleaned, 2)), CppTypeSpec("scalar", "Integer")
            is_real = ("." in cleaned or "e" in cleaned.lower())
            return cleaned, CppTypeSpec("scalar", "Real" if is_real else "Integer")

        if nt in ("true", "false", "boolean_literal") or raw in ("true", "false"):
            return raw.lower(), CppTypeSpec("scalar", "Boolean")

        if nt == "char_literal":
            return python_str_to_flowgorithm_expr(decode_cpp_escapes(raw[1:-1])), CppTypeSpec("scalar", "String")

        if nt in ("string_literal", "concatenated_string", "raw_string_literal"):
            return python_str_to_flowgorithm_expr(self._extract_cpp_string_value(node)), CppTypeSpec("scalar", "String")

        if nt == "this" or raw == "this":
            cname = ctx.current_class.name if ctx.current_class else None
            return ctx.self_id_var or "0", CppTypeSpec("class", "Integer", class_name=cname)

        if nt in ("null", "nullptr") or raw in ("NULL", "nullptr"):
            self.warnings.warn("Null pointer literal mapped to -1 sentinel Object ID.", node)
            return "-1", CppTypeSpec("scalar", "Integer")

        if nt in ("identifier", "field_identifier"):
            b = ctx.lookup(raw)
            if b is not None:
                return b.flow_name, b.type_spec
            if ctx.current_class is not None:
                fld = ctx.current_class.get_field(raw)
                if fld is not None:
                    if fld.is_static:
                        return f"{ctx.current_class.static_array_names[raw]}[0]", fld.type_spec
                    return f"{ctx.current_class.field_array_names[raw]}[{ctx.self_id_var}]", fld.type_spec
            if raw in self.const_expr_map:
                ce, ct = self.const_expr_map[raw]
                return ce, CppTypeSpec("scalar", ct)
            if raw in ("M_PI", "PI"):
                return "pi", CppTypeSpec("scalar", "Real")
            if raw == "INT_MAX":
                return "2147483647", CppTypeSpec("scalar", "Integer")
            if raw == "INT_MIN":
                return "-2147483648", CppTypeSpec("scalar", "Integer")
            return to_camel_identifier(raw), CppTypeSpec("scalar", "Integer")

        if nt == "qualified_identifier":
            if "::" in raw:
                cls_nm, member = raw.split("::", 1)
                if cls_nm in self.unit.classes:
                    fld = self.unit.classes[cls_nm].get_field(member)
                    if fld is not None and fld.is_static:
                        return f"{self.unit.classes[cls_nm].static_array_names[member]}[0]", fld.type_spec
            stripped = raw.split("::")[-1].strip()
            if stripped in self.const_expr_map:
                ce, ct = self.const_expr_map[stripped]
                return ce, CppTypeSpec("scalar", ct)
            return to_camel_identifier(stripped), CppTypeSpec("scalar", "Integer")

        if nt == "subscript_expression":
            arg_n = node.child_by_field_name("argument")
            idx_expr = self._extract_subscript_index(node, ctx, pre)
            base_expr, base_spec = self._lower_expr(arg_n, ctx, pre)
            if base_spec.kind == "map":
                mb = ctx.lookup(node_text(arg_n).strip()) if arg_n.type == "identifier" else None
                if mb is not None and mb.type_spec.kind == "map":
                    kt = mb.type_spec.key_type.flow_type if mb.type_spec.key_type else "Integer"
                    val_spec = mb.type_spec.val_type or CppTypeSpec("scalar", "Integer")
                    vt = val_spec.flow_type
                    sz_lval = f"{mb.size_var_name}[0]" if mb.size_is_ref_array else mb.size_var_name
                    self.needed_map_get.add((kt, vt))
                    get_fn = self.map_get_names[(kt, vt)]
                    return f"{get_fn}({mb.flow_name}, {mb.val_array_name}, {sz_lval}, {idx_expr})", val_spec
            if base_spec.kind == "scalar" and base_spec.flow_type == "String":
                return f"Char({base_expr}, {idx_expr})", CppTypeSpec("scalar", "String")
            if base_spec.kind not in ("array", "vector"):
                self.warnings.error(
                    f"Subscript access on non-indexable type '{base_spec.kind}' is not supported yet.",
                    node,
                )
                return "0", CppTypeSpec("scalar", "Integer")
            elem_spec = base_spec.elem_type or CppTypeSpec("scalar", base_spec.flow_type)
            return f"{base_expr}[{idx_expr}]", elem_spec

        if nt == "field_expression":
            return self._lower_lvalue(node, ctx, pre)

        if nt == "unary_expression":
            op = self._unary_op_str(node)
            a_str, a_spec = self._lower_expr(node.child_by_field_name("argument"), ctx, pre)
            if op == "!":
                return f"NOT ({a_str})", CppTypeSpec("scalar", "Boolean")
            if op == "-":
                return (f"-({a_str})" if " " in a_str else f"-{a_str}"), a_spec
            if op == "+":
                return a_str, a_spec
            if op == "~":
                self.warnings.error("Bitwise NOT ('~') is not supported yet in Flowgorithm.", node)
                return a_str, a_spec
            self.warnings.error(f"Unary operator '{op}' is not supported yet in Flowgorithm.", node)
            return a_str, a_spec

        if nt == "pointer_expression":
            self.warnings.error(f"Pointer operator ('{raw}') is not supported yet in Flowgorithm.", node)
            if node.named_children:
                return self._lower_expr(node.named_children[-1], ctx, pre)
            return "0", CppTypeSpec("scalar", "Integer")

        if nt in ("new_expression", "delete_expression"):
            self.warnings.error(f"Dynamic memory operator ('{raw}') is not supported yet in Flowgorithm.", node)
            return "-1", CppTypeSpec("scalar", "Integer")

        if nt == "lambda_expression":
            self.warnings.error("Standalone C++ lambda expressions are not supported yet in Flowgorithm.", node)
            return "0", CppTypeSpec("scalar", "Integer")

        if nt in (
            "sizeof_expression", "alignof_expression", "offsetof_expression",
            "typeid_expression", "co_await_expression", "fold_expression",
            "throw_statement", "user_defined_literal",
        ):
            self.warnings.error(f"C++ expression '{nt}' ('{raw[:60]}') is not supported yet in Flowgorithm.", node)
            return "0", CppTypeSpec("scalar", "Integer")

        if nt == "assignment_expression":
            lhs_node = node.child_by_field_name("left")
            rhs_node = node.child_by_field_name("right")
            op = self._assign_op_str(node)
            lval, lspec = self._lower_lvalue(lhs_node, ctx, pre)
            rval, rspec = self._lower_expr(rhs_node, ctx, pre)
            if op == "=":
                pre.append(FprgAssign(variable=lval, expression=rval))
            else:
                base_op = op[:-1]
                if base_op == "+" and (lspec.flow_type == "String" or rspec.flow_type == "String"):
                    comb = f"{lval} & ({rval})"
                elif base_op == "%":
                    comb = f"({lval}) MOD ({rval})"
                elif base_op == "/" and lspec.flow_type == "Integer" and rspec.flow_type == "Integer":
                    comb = f"Int(({lval}) / ({rval}))"
                elif base_op in ("+", "-", "*", "/"):
                    comb = f"{lval} {base_op} ({rval})"
                else:
                    self.warnings.error(f"Bitwise compound assignment '{op}' is not supported yet in Flowgorithm.", node)
                    comb = rval
                pre.append(FprgAssign(variable=lval, expression=comb))
            return lval, lspec

        if nt == "update_expression":
            arg_n = node.child_by_field_name("argument")
            lval, lspec = self._lower_lvalue(arg_n, ctx, pre)
            delta = "+" if "++" in raw else "-"
            if raw.startswith("++") or raw.startswith("--"):
                pre.append(FprgAssign(variable=lval, expression=f"{lval} {delta} 1"))
                return lval, lspec
            tmp = ctx.declare_temp("postTmp", lspec.flow_type, pre)
            pre.append(FprgAssign(variable=tmp, expression=lval))
            pre.append(FprgAssign(variable=lval, expression=f"{lval} {delta} 1"))
            return tmp, lspec

        if nt == "binary_expression":
            op = self._binary_op_str(node)
            ls, lt = self._lower_expr(node.child_by_field_name("left"), ctx, pre)
            rs, rt = self._lower_expr(node.child_by_field_name("right"), ctx, pre)

            if op == "&&":
                return f"({ls}) AND ({rs})", CppTypeSpec("scalar", "Boolean")
            if op == "||":
                return f"({ls}) OR ({rs})", CppTypeSpec("scalar", "Boolean")
            if op == "==":
                return f"{ls} = {rs}", CppTypeSpec("scalar", "Boolean")
            if op == "!=":
                return f"{ls} <> {rs}", CppTypeSpec("scalar", "Boolean")
            if op in ("<", "<=", ">", ">="):
                return f"{ls} {op} {rs}", CppTypeSpec("scalar", "Boolean")
            if op == "%":
                return f"({ls}) MOD ({rs})", CppTypeSpec("scalar", "Integer")
            if op == "+":
                if lt.flow_type == "String" or rt.flow_type == "String":
                    lw = f"({ls})" if any(k in ls for k in (" = ", " <> ", " AND ", " OR ")) else ls
                    rw = f"({rs})" if any(k in rs for k in (" = ", " <> ", " AND ", " OR ")) else rs
                    return f"{lw} & {rw}", CppTypeSpec("scalar", "String")
                res_ft = "Real" if (lt.flow_type == "Real" or rt.flow_type == "Real") else "Integer"
                return f"{ls} + {rs}", CppTypeSpec("scalar", res_ft)
            if op in ("-", "*"):
                res_ft = "Real" if (lt.flow_type == "Real" or rt.flow_type == "Real") else "Integer"
                return f"{ls} {op} {rs}", CppTypeSpec("scalar", res_ft)
            if op == "/":
                if lt.flow_type == "Integer" and rt.flow_type == "Integer":
                    return f"Int(({ls}) / ({rs}))", CppTypeSpec("scalar", "Integer")
                return f"({ls}) / ({rs})", CppTypeSpec("scalar", "Real")
            if op in ("&", "|", "^", "<<", ">>", "<=>"):
                self.warnings.error(f"Operator '{op}' is not supported yet in Flowgorithm.", node)
                return f"({ls})", lt
            self.warnings.error(f"Binary operator '{op}' is not supported yet in Flowgorithm.", node)
            return f"({ls})", lt

        if nt == "conditional_expression":
            c_str, _ = self._lower_expr(node.child_by_field_name("condition"), ctx, pre)
            t_pre: List[FprgStmt] = []
            t_str, t_spec = self._lower_expr(node.child_by_field_name("consequence"), ctx, t_pre)
            e_pre: List[FprgStmt] = []
            e_str, _ = self._lower_expr(node.child_by_field_name("alternative"), ctx, e_pre)
            tmp = ctx.declare_temp("ternVal", t_spec.flow_type, pre)
            t_pre.append(FprgAssign(variable=tmp, expression=t_str))
            e_pre.append(FprgAssign(variable=tmp, expression=e_str))
            pre.append(FprgIf(expression=c_str, then_branch=t_pre, else_branch=e_pre))
            return tmp, t_spec

        if nt in ("cast_expression", "call_expression") and self._is_type_cast(node):
            return self._lower_cast(node, ctx, pre)

        if nt == "call_expression":
            return self._lower_call_expr(node, ctx, pre)

        if nt == "compound_literal_expression":
            tname = node_text(node.child_by_field_name("type")).split("::")[-1].strip()
            val = node.child_by_field_name("value")
            if tname in self.unit.classes and val is not None:
                return self._build_ctor_call_expr(tname, list(val.named_children), ctx, pre), CppTypeSpec("class", "Integer", class_name=tname)

        self.warnings.error(f"Unsupported C++ expression '{nt}' ('{raw[:60]}').", node)
        return "0", CppTypeSpec("scalar", "Integer")

    def _lower_call_stmt(self, call_node: Any, ctx: FunctionContext, out: List[FprgStmt]) -> None:
        expr_or_none, _, post_stmts = self._translate_call(call_node, ctx, out)
        if expr_or_none is not None:
            out.append(FprgCall(expression=expr_or_none))
        out.extend(post_stmts)

    def _lower_call_expr(self, call_node: Any, ctx: FunctionContext, pre: List[FprgStmt]) -> Tuple[str, CppTypeSpec]:
        expr_or_none, rspec, post_stmts = self._translate_call(call_node, ctx, pre)
        if post_stmts and expr_or_none is not None and rspec.flow_type != "None":
            tmp = ctx.declare_temp("callRes", rspec.flow_type, pre)
            pre.append(FprgAssign(variable=tmp, expression=expr_or_none))
            pre.extend(post_stmts)
            return tmp, rspec
        return expr_or_none or "0", rspec

    def _translate_call(
        self,
        call_node: Any,
        ctx: FunctionContext,
        pre: List[FprgStmt],
    ) -> Tuple[Optional[str], CppTypeSpec, List[FprgStmt]]:
        fn_node = call_node.child_by_field_name("function")
        args_node = call_node.child_by_field_name("arguments")
        arg_nodes = list(args_node.named_children) if args_node is not None else []
        post_stmts: List[FprgStmt] = []

        if fn_node is not None and fn_node.type == "field_expression":
            recv_node = fn_node.child_by_field_name("argument")
            mname = node_text(fn_node.child_by_field_name("field")).strip()

            if recv_node.type == "identifier":
                vb = ctx.lookup(node_text(recv_node).strip())
                if vb is not None and vb.type_spec.kind == "vector":
                    res_e, res_t = self._handle_vector_method(vb, mname, arg_nodes, ctx, pre, call_node=call_node)
                    return res_e, res_t, []
                if vb is not None and vb.type_spec.kind == "map":
                    res_e, res_t = self._handle_map_method(vb, mname, arg_nodes, ctx, pre, call_node=call_node)
                    return res_e, res_t, []

            recv_expr, recv_spec = self._lower_expr(recv_node, ctx, pre)
            if recv_spec.kind == "scalar" and recv_spec.flow_type == "String":
                if mname in ("size", "length"):
                    return f"Len({recv_expr})", CppTypeSpec("scalar", "Integer"), []
                if mname == "empty":
                    return f"(Len({recv_expr}) = 0)", CppTypeSpec("scalar", "Boolean"), []
                if mname == "clear":
                    lval, _ = self._lower_lvalue(recv_node, ctx, pre)
                    pre.append(FprgAssign(variable=lval, expression='""'))
                    return None, CppTypeSpec("void", "None"), []
                if mname == "at" and arg_nodes:
                    idx_e, _ = self._lower_expr(arg_nodes[0], ctx, pre)
                    return f"Char({recv_expr}, {idx_e})", CppTypeSpec("scalar", "String"), []
                if mname == "front":
                    return f"Char({recv_expr}, 0)", CppTypeSpec("scalar", "String"), []
                if mname == "back":
                    return f"Char({recv_expr}, Len({recv_expr}) - 1)", CppTypeSpec("scalar", "String"), []
                if mname in ("push_back", "append") and arg_nodes:
                    lval, _ = self._lower_lvalue(recv_node, ctx, pre)
                    add_e, _ = self._lower_expr(arg_nodes[0], ctx, pre)
                    pre.append(FprgAssign(variable=lval, expression=f"{lval} & ({add_e})"))
                    return None, CppTypeSpec("void", "None"), []
                self.warnings.error(f"std::string method '{mname}()' is not supported yet in Flowgorithm.", call_node)
                return None, CppTypeSpec("void", "None"), []

            target_cls = (
                ctx.current_class.name
                if (node_text(recv_node).strip() == "this" and ctx.current_class)
                else recv_spec.class_name
            )
            if target_cls and target_cls in self.unit.classes:
                cdef = self.unit.classes[target_cls]
                meth = self._resolve_overload([m for m in cdef.methods if m.cpp_name == mname], len(arg_nodes))
                if meth is not None:
                    self_arg = ctx.self_id_var if node_text(recv_node).strip() == "this" else recv_expr
                    call_args = [] if meth.is_static else [self_arg]
                    call_args.extend(self._prepare_call_args(meth, arg_nodes, ctx, pre, post_stmts))
                    for req_c in meth.needed_classes:
                        call_args.extend(self.unit.classes[req_c].store_arg_names())
                    return f"{meth.flow_name}({', '.join(call_args)})", meth.return_type, post_stmts
            self.warnings.error(
                f"Unsupported method call '{node_text(fn_node).strip()}()'.",
                call_node,
            )
            return None, CppTypeSpec("void", "None"), []

        fn_raw = node_text(fn_node).strip()
        fn_base = fn_raw.split("::")[-1].strip()
        if fn_base in self.unit.classes and "::" not in fn_raw:
            return (
                self._build_ctor_call_expr(fn_base, arg_nodes, ctx, pre),
                CppTypeSpec("class", "Integer", class_name=fn_base),
                [],
            )

        if "::" in fn_raw:
            prefix, member = fn_raw.split("::", 1)
            if prefix in self.unit.classes:
                cdef = self.unit.classes[prefix]
                meth = self._resolve_overload([m for m in cdef.methods if m.cpp_name == member], len(arg_nodes))
                if meth is not None:
                    call_args = self._prepare_call_args(meth, arg_nodes, ctx, pre, post_stmts)
                    for req_c in meth.needed_classes:
                        call_args.extend(self.unit.classes[req_c].store_arg_names())
                    return f"{meth.flow_name}({', '.join(call_args)})", meth.return_type, post_stmts

        if ctx.current_class is not None:
            meth = self._resolve_overload(
                [m for m in ctx.current_class.methods if m.cpp_name == fn_base], len(arg_nodes)
            )
            if meth is not None:
                call_args = [] if meth.is_static else [ctx.self_id_var]
                call_args.extend(self._prepare_call_args(meth, arg_nodes, ctx, pre, post_stmts))
                for req_c in meth.needed_classes:
                    call_args.extend(self.unit.classes[req_c].store_arg_names())
                return f"{meth.flow_name}({', '.join(call_args)})", meth.return_type, post_stmts

        intrinsic = self._try_builtin_intrinsic(fn_base, arg_nodes, ctx, pre)
        if intrinsic is not None:
            return intrinsic[0], intrinsic[1], []

        target_fn = self._resolve_overload([f for f in self.unit.free_functions if f.cpp_name == fn_base], len(arg_nodes))
        if target_fn is not None:
            call_args = self._prepare_call_args(target_fn, arg_nodes, ctx, pre, post_stmts)
            for req_c in target_fn.needed_classes:
                call_args.extend(self.unit.classes[req_c].store_arg_names())
            return f"{target_fn.flow_name}({', '.join(call_args)})", target_fn.return_type, post_stmts

        self.warnings.error(f"Unsupported function call '{fn_raw}()'.", call_node)
        return None, CppTypeSpec("void", "None"), []

    def _handle_map_method(
        self,
        mb: VarBinding,
        mname: str,
        arg_nodes: List[Any],
        ctx: FunctionContext,
        pre: List[FprgStmt],
        call_node: Any = None,
    ) -> Tuple[Optional[str], CppTypeSpec]:
        key_spec = mb.type_spec.key_type or CppTypeSpec("scalar", "Integer")
        val_spec = mb.type_spec.val_type or CppTypeSpec("scalar", "Integer")
        kt, vt = key_spec.flow_type, val_spec.flow_type
        sz_lval = f"{mb.size_var_name}[0]" if mb.size_is_ref_array else mb.size_var_name
        keys_arr, vals_arr = mb.flow_name, mb.val_array_name

        if mname == "size":
            return sz_lval, CppTypeSpec("scalar", "Integer")

        if mname == "empty":
            return f"({sz_lval} = 0)", CppTypeSpec("scalar", "Boolean")

        if mname == "clear":
            pre.append(FprgAssign(variable=sz_lval, expression="0"))
            return None, CppTypeSpec("void", "None")

        if mname == "at" and arg_nodes:
            k_expr, _ = self._lower_expr(arg_nodes[0], ctx, pre)
            self.needed_map_get.add((kt, vt))
            return f"{self.map_get_names[(kt, vt)]}({keys_arr}, {vals_arr}, {sz_lval}, {k_expr})", val_spec

        if mname == "count" and arg_nodes:
            k_expr, _ = self._lower_expr(arg_nodes[0], ctx, pre)
            self.needed_map_count.add(kt)
            return f"{self.map_count_names[kt]}({keys_arr}, {sz_lval}, {k_expr})", CppTypeSpec("scalar", "Integer")

        if mname == "contains" and arg_nodes:
            k_expr, _ = self._lower_expr(arg_nodes[0], ctx, pre)
            self.needed_map_find.add(kt)
            return f"({self.map_find_names[kt]}({keys_arr}, {sz_lval}, {k_expr}) <> -1)", CppTypeSpec("scalar", "Boolean")

        if mname == "find" and arg_nodes:
            k_expr, _ = self._lower_expr(arg_nodes[0], ctx, pre)
            self.needed_map_find_iter.add(kt)
            return (
                f"{self.map_find_iter_names[kt]}({keys_arr}, {sz_lval}, {k_expr})",
                CppTypeSpec(
                    kind="map_iter",
                    flow_type="Integer",
                    key_type=key_spec,
                    val_type=val_spec,
                    iter_target=mb.cpp_name,
                ),
            )

        if mname in ("begin", "cbegin"):
            return "0", CppTypeSpec(
                kind="map_iter",
                flow_type="Integer",
                key_type=key_spec,
                val_type=val_spec,
                iter_target=mb.cpp_name,
            )

        if mname in ("end", "cend"):
            return sz_lval, CppTypeSpec(
                kind="map_iter",
                flow_type="Integer",
                key_type=key_spec,
                val_type=val_spec,
                iter_target=mb.cpp_name,
            )

        if mname in ("insert", "emplace") and arg_nodes:
            if mname == "emplace" and len(arg_nodes) >= 2:
                k_expr, _ = self._lower_expr(arg_nodes[0], ctx, pre)
                v_expr, _ = self._lower_expr(arg_nodes[1], ctx, pre)
            else:
                kv = self._extract_pair_exprs(arg_nodes[0], ctx, pre)
                if kv is None:
                    self.warnings.error(
                        f"Unsupported argument '{node_text(arg_nodes[0]).strip()}' in map.{mname}().",
                        call_node or arg_nodes[0],
                    )
                    return None, CppTypeSpec("void", "None")
                k_expr, v_expr = kv
            k_tmp = ctx.declare_temp("mapKey", kt, pre)
            pre.append(FprgAssign(variable=k_tmp, expression=k_expr))
            self.needed_map_find.add(kt)
            find_fn = self.map_find_names[kt]
            set_fn = self._get_map_set_helper(kt, vt, mb.type_spec.is_ordered_map)
            pre.append(FprgIf(
                expression=f"{find_fn}({keys_arr}, {sz_lval}, {k_tmp}) = -1",
                then_branch=[
                    FprgAssign(
                        variable=sz_lval,
                        expression=f"{set_fn}({keys_arr}, {vals_arr}, {sz_lval}, {k_tmp}, {v_expr})",
                    )
                ],
                else_branch=[],
            ))
            return None, CppTypeSpec("void", "None")

        if mname == "insert_or_assign" and len(arg_nodes) >= 2:
            k_expr, _ = self._lower_expr(arg_nodes[0], ctx, pre)
            v_expr, _ = self._lower_expr(arg_nodes[1], ctx, pre)
            set_fn = self._get_map_set_helper(kt, vt, mb.type_spec.is_ordered_map)
            pre.append(FprgAssign(
                variable=sz_lval,
                expression=f"{set_fn}({keys_arr}, {vals_arr}, {sz_lval}, {k_expr}, {v_expr})",
            ))
            return None, CppTypeSpec("void", "None")

        if mname == "erase" and arg_nodes:
            arg_expr, arg_spec = self._lower_expr(arg_nodes[0], ctx, pre)
            old_sz = ctx.declare_temp("oldMapSz", "Integer", pre)
            pre.append(FprgAssign(variable=old_sz, expression=sz_lval))
            if arg_spec.kind == "map_iter":
                self.needed_map_erase_at.add((kt, vt))
                erase_fn = self.map_erase_at_names[(kt, vt)]
            else:
                self.needed_map_erase.add((kt, vt))
                erase_fn = self.map_erase_names[(kt, vt)]
            pre.append(FprgAssign(
                variable=sz_lval,
                expression=f"{erase_fn}({keys_arr}, {vals_arr}, {sz_lval}, {arg_expr})",
            ))
            return f"({old_sz} - {sz_lval})", CppTypeSpec("scalar", "Integer")

        self.warnings.error(f"std::map method '{mname}()' is not supported yet in Flowgorithm.", call_node)
        return None, CppTypeSpec("void", "None")

    def _handle_vector_method(
        self,
        vb: VarBinding,
        mname: str,
        arg_nodes: List[Any],
        ctx: FunctionContext,
        pre: List[FprgStmt],
        call_node: Any = None,
    ) -> Tuple[Optional[str], CppTypeSpec]:
        sz_lval = f"{vb.size_var_name}[0]" if vb.size_is_ref_array else vb.size_var_name
        elem_spec = vb.type_spec.elem_type or CppTypeSpec("scalar", vb.type_spec.flow_type)

        if mname in ("push_back", "emplace_back"):
            if (
                mname == "emplace_back"
                and elem_spec.kind == "class"
                and elem_spec.class_name in self.unit.classes
                and len(arg_nodes) != 1
            ):
                val_expr = self._build_ctor_call_expr(elem_spec.class_name, arg_nodes, ctx, pre)
            elif arg_nodes:
                val_expr, _ = self._lower_expr(arg_nodes[0], ctx, pre)
            else:
                val_expr = elem_spec.default_literal()
            ft = vb.type_spec.flow_type
            self.needed_push_helpers.add(ft)
            hname = self.push_helper_names[ft]
            pre.append(FprgAssign(variable=sz_lval, expression=f"{hname}({vb.flow_name}, {sz_lval}, {val_expr})"))
            return None, CppTypeSpec("void", "None")

        if mname == "pop_back":
            self.need_pop_helper = True
            pre.append(FprgAssign(variable=sz_lval, expression=f"{self.pop_helper_name}({sz_lval})"))
            return None, CppTypeSpec("void", "None")

        if mname == "clear":
            pre.append(FprgAssign(variable=sz_lval, expression="0"))
            return None, CppTypeSpec("void", "None")

        if mname == "size":
            return sz_lval, CppTypeSpec("scalar", "Integer")

        if mname == "empty":
            return f"({sz_lval} = 0)", CppTypeSpec("scalar", "Boolean")

        if mname == "at" and arg_nodes:
            idx_e, _ = self._lower_expr(arg_nodes[0], ctx, pre)
            return f"{vb.flow_name}[{idx_e}]", elem_spec

        if mname == "front":
            return f"{vb.flow_name}[0]", elem_spec

        if mname == "back":
            return f"{vb.flow_name}[{sz_lval} - 1]", elem_spec

        if mname == "reserve":
            return None, CppTypeSpec("void", "None")

        self.warnings.error(f"std::vector method '{mname}()' is not supported yet in Flowgorithm.", call_node)
        return None, CppTypeSpec("void", "None")

    def _build_ctor_call_expr(self, cname: str, arg_nodes: List[Any], ctx: FunctionContext, pre: List[FprgStmt]) -> str:
        cdef = self.unit.classes[cname]
        ctor = self._resolve_overload(cdef.constructors, len(arg_nodes)) or cdef.constructors[0]
        post_dummy: List[FprgStmt] = []
        call_args = self._prepare_call_args(ctor, arg_nodes, ctx, pre, post_dummy)
        pre.extend(post_dummy)
        for req_c in ctor.needed_classes:
            call_args.extend(self.unit.classes[req_c].store_arg_names())
        return f"{ctor.flow_name}({', '.join(call_args)})"

    def _prepare_call_args(
        self,
        target_fn: CppFuncDef,
        arg_nodes: List[Any],
        ctx: FunctionContext,
        pre: List[FprgStmt],
        post: List[FprgStmt],
    ) -> List[str]:
        out_args: List[str] = []
        for idx, p in enumerate(target_fn.params):
            a_node = arg_nodes[idx] if idx < len(arg_nodes) else p.default_node
            if p.type_spec.kind == "map":
                mname = node_text(a_node).strip() if a_node is not None else ""
                mb = ctx.lookup(mname)
                if mb is not None and mb.type_spec.kind == "map":
                    out_args.append(mb.flow_name)
                    out_args.append(mb.val_array_name)
                    if p.type_spec.is_ref and not p.type_spec.is_const:
                        if mb.size_is_ref_array:
                            out_args.append(mb.size_var_name)
                        else:
                            if not mb.size_box_name:
                                mb.size_box_name = ctx.declare_temp(
                                    f"{mb.flow_name}SizeBox", "Integer", pre, is_array=True, size_expr="1"
                                )
                            pre.append(FprgAssign(variable=f"{mb.size_box_name}[0]", expression=mb.size_var_name))
                            out_args.append(mb.size_box_name)
                            post.append(FprgAssign(variable=mb.size_var_name, expression=f"{mb.size_box_name}[0]"))
                    else:
                        out_args.append(f"{mb.size_var_name}[0]" if mb.size_is_ref_array else mb.size_var_name)
                    continue
            if p.type_spec.kind == "vector":
                vname = node_text(a_node).strip() if a_node is not None else ""
                vb = ctx.lookup(vname)
                if vb is not None and vb.type_spec.kind == "vector":
                    out_args.append(vb.flow_name)
                    if p.type_spec.is_ref and not p.type_spec.is_const:
                        if vb.size_is_ref_array:
                            out_args.append(vb.size_var_name)
                        else:
                            if not vb.size_box_name:
                                vb.size_box_name = ctx.declare_temp(
                                    f"{vb.flow_name}SizeBox", "Integer", pre, is_array=True, size_expr="1"
                                )
                            pre.append(FprgAssign(variable=f"{vb.size_box_name}[0]", expression=vb.size_var_name))
                            out_args.append(vb.size_box_name)
                            post.append(FprgAssign(variable=vb.size_var_name, expression=f"{vb.size_box_name}[0]"))
                    else:
                        out_args.append(f"{vb.size_var_name}[0]" if vb.size_is_ref_array else vb.size_var_name)
                    continue
            if a_node is not None:
                out_args.append(self._lower_expr(a_node, ctx, pre)[0])
            else:
                out_args.append(p.type_spec.default_literal())
        return out_args

    def _try_builtin_intrinsic(
        self,
        fn_base: str,
        arg_nodes: List[Any],
        ctx: FunctionContext,
        pre: List[FprgStmt],
    ) -> Optional[Tuple[str, CppTypeSpec]]:
        args = [self._lower_expr(a, ctx, pre) for a in arg_nodes]
        if fn_base in ("abs", "fabs", "labs", "llabs") and len(args) == 1:
            return f"Abs({args[0][0]})", args[0][1]
        if fn_base == "sqrt" and len(args) == 1:
            return f"Sqrt({args[0][0]})", CppTypeSpec("scalar", "Real")
        if fn_base == "pow" and len(args) == 2:
            return f"(({args[0][0]}) ^ ({args[1][0]}))", CppTypeSpec("scalar", "Real")
        if fn_base == "sin" and len(args) == 1:
            return f"Sin({args[0][0]})", CppTypeSpec("scalar", "Real")
        if fn_base == "cos" and len(args) == 1:
            return f"Cos({args[0][0]})", CppTypeSpec("scalar", "Real")
        if fn_base == "tan" and len(args) == 1:
            return f"Tan({args[0][0]})", CppTypeSpec("scalar", "Real")
        if fn_base == "asin" and len(args) == 1:
            return f"Arcsin({args[0][0]})", CppTypeSpec("scalar", "Real")
        if fn_base == "acos" and len(args) == 1:
            return f"Arccos({args[0][0]})", CppTypeSpec("scalar", "Real")
        if fn_base == "atan" and len(args) == 1:
            return f"Arctan({args[0][0]})", CppTypeSpec("scalar", "Real")
        if fn_base == "log" and len(args) == 1:
            return f"Ln({args[0][0]})", CppTypeSpec("scalar", "Real")
        if fn_base == "log10" and len(args) == 1:
            return f"Log10({args[0][0]})", CppTypeSpec("scalar", "Real")
        if fn_base in ("floor", "trunc") and len(args) == 1:
            return f"Int({args[0][0]})", CppTypeSpec("scalar", "Integer")
        if fn_base == "to_string" and len(args) == 1:
            return f"ToString({args[0][0]})", CppTypeSpec("scalar", "String")
        if fn_base in ("stoi", "stol", "stoll", "atoi") and len(args) >= 1:
            return f"ToInteger({args[0][0]})", CppTypeSpec("scalar", "Integer")
        if fn_base in ("stod", "stof", "stold", "atof") and len(args) >= 1:
            return f"ToReal({args[0][0]})", CppTypeSpec("scalar", "Real")
        if fn_base == "rand" and len(args) == 0:
            return "Random(32768)", CppTypeSpec("scalar", "Integer")
        if fn_base == "min" and len(args) == 2:
            res_ft = "Real" if (args[0][1].flow_type == "Real" or args[1][1].flow_type == "Real") else args[0][1].flow_type
            tmp = ctx.declare_temp("minVal", res_ft, pre)
            pre.append(FprgIf(
                expression=f"({args[0][0]}) <= ({args[1][0]})",
                then_branch=[FprgAssign(variable=tmp, expression=args[0][0])],
                else_branch=[FprgAssign(variable=tmp, expression=args[1][0])],
            ))
            return tmp, CppTypeSpec("scalar", res_ft)
        if fn_base == "max" and len(args) == 2:
            res_ft = "Real" if (args[0][1].flow_type == "Real" or args[1][1].flow_type == "Real") else args[0][1].flow_type
            tmp = ctx.declare_temp("maxVal", res_ft, pre)
            pre.append(FprgIf(
                expression=f"({args[0][0]}) >= ({args[1][0]})",
                then_branch=[FprgAssign(variable=tmp, expression=args[0][0])],
                else_branch=[FprgAssign(variable=tmp, expression=args[1][0])],
            ))
            return tmp, CppTypeSpec("scalar", res_ft)
        return None

    def _is_type_cast(self, node: Any) -> bool:
        if node.type == "cast_expression":
            return True
        if node.type == "call_expression":
            fn = node.child_by_field_name("function")
            if fn is not None:
                txt = node_text(fn).strip()
                if txt.startswith(("static_cast<", "reinterpret_cast<", "const_cast<", "dynamic_cast<")):
                    return True
                if fn.type == "primitive_type" or txt in ("int", "double", "float", "bool", "long"):
                    return True
        return False

    def _lower_cast(self, node: Any, ctx: FunctionContext, pre: List[FprgStmt]) -> Tuple[str, CppTypeSpec]:
        if node.type == "cast_expression":
            tp_txt = node_text(node.child_by_field_name("type")).strip()
            val_n = node.child_by_field_name("value")
        else:
            tp_txt = node_text(node.child_by_field_name("function")).strip()
            args_n = node.child_by_field_name("arguments")
            val_n = args_n.named_children[0] if (args_n and args_n.named_children) else None
        v_str, v_spec = self._lower_expr(val_n, ctx, pre)
        if any(k in tp_txt for k in ("double", "float")):
            if v_spec.flow_type == "String":
                return f"ToReal({v_str})", CppTypeSpec("scalar", "Real")
            return f"({v_str} * 1.0)", CppTypeSpec("scalar", "Real")
        if any(k in tp_txt for k in ("int", "long", "short", "size_t")):
            if v_spec.flow_type == "String":
                return f"ToInteger({v_str})", CppTypeSpec("scalar", "Integer")
            if v_spec.flow_type == "Real":
                return f"Int({v_str})", CppTypeSpec("scalar", "Integer")
            return v_str, CppTypeSpec("scalar", "Integer")
        return v_str, v_spec

    def _build_vec_push_helper(self, flow_type: str) -> FprgFunction:
        hname = self.push_helper_names[flow_type]
        return FprgFunction(
            name=hname,
            return_type="Integer",
            return_variable="nextSize",
            parameters=[
                FprgParam(name="arr", param_type=flow_type, is_array=True),
                FprgParam(name="curSize", param_type="Integer", is_array=False),
                FprgParam(name="val", param_type=flow_type, is_array=False),
            ],
            body=[
                FprgComment(text=f"std::vector<{flow_type}>::push_back capacity check & append helper"),
                FprgDeclare(name="nextSize", var_type="Integer", is_array=False, size=""),
                FprgIf(
                    expression="curSize < Size(arr)",
                    then_branch=[
                        FprgAssign(variable="arr[curSize]", expression="val"),
                        FprgAssign(variable="nextSize", expression="curSize + 1"),
                    ],
                    else_branch=[
                        FprgOutput(
                            expression='"[Vector Capacity Overflow] Increase --vector-capacity (" & ToString(Size(arr)) & ")"',
                            newline=True,
                        ),
                        FprgAssign(variable="nextSize", expression="curSize"),
                    ],
                ),
            ],
        )

    def _build_vec_pop_helper(self) -> FprgFunction:
        return FprgFunction(
            name=self.pop_helper_name,
            return_type="Integer",
            return_variable="nextSize",
            parameters=[FprgParam(name="curSize", param_type="Integer", is_array=False)],
            body=[
                FprgComment(text="std::vector::pop_back helper"),
                FprgDeclare(name="nextSize", var_type="Integer", is_array=False, size=""),
                FprgIf(
                    expression="curSize > 0",
                    then_branch=[FprgAssign(variable="nextSize", expression="curSize - 1")],
                    else_branch=[FprgAssign(variable="nextSize", expression="0")],
                ),
            ],
        )

    def _new_helper_scope(self) -> IdentifierScope:
        return IdentifierScope(forbidden_lower=self.all_fn_names_lower)

    def _build_map_find_helper(self, kt: str) -> FprgFunction:
        sc = self._new_helper_scope()
        hname = self.map_find_names[kt]
        p_keys = sc.allocate("keys")
        p_size = sc.allocate("curSize")
        p_key = sc.allocate("targetKey")
        v_res = sc.allocate("foundIdx")
        v_i = sc.allocate("i")
        return FprgFunction(
            name=hname,
            return_type="Integer",
            return_variable=v_res,
            parameters=[
                FprgParam(name=p_keys, param_type=kt, is_array=True),
                FprgParam(name=p_size, param_type="Integer", is_array=False),
                FprgParam(name=p_key, param_type=kt, is_array=False),
            ],
            body=[
                FprgComment(text=f"Map linear key lookup helper ({kt}) -> index or -1"),
                FprgDeclare(name=v_res, var_type="Integer"),
                FprgDeclare(name=v_i, var_type="Integer"),
                FprgAssign(variable=v_res, expression="-1"),
                FprgAssign(variable=v_i, expression="0"),
                FprgWhile(
                    expression=f"{v_i} < {p_size} AND {v_res} = -1",
                    body=[
                        FprgIf(
                            expression=f"{p_keys}[{v_i}] = {p_key}",
                            then_branch=[FprgAssign(variable=v_res, expression=v_i)],
                            else_branch=[FprgAssign(variable=v_i, expression=f"{v_i} + 1")],
                        )
                    ],
                ),
            ],
        )

    def _build_map_find_iter_helper(self, kt: str) -> FprgFunction:
        sc = self._new_helper_scope()
        hname = self.map_find_iter_names[kt]
        p_keys = sc.allocate("keys")
        p_size = sc.allocate("curSize")
        p_key = sc.allocate("targetKey")
        v_res = sc.allocate("foundIdx")
        v_i = sc.allocate("i")
        return FprgFunction(
            name=hname,
            return_type="Integer",
            return_variable=v_res,
            parameters=[
                FprgParam(name=p_keys, param_type=kt, is_array=True),
                FprgParam(name=p_size, param_type="Integer", is_array=False),
                FprgParam(name=p_key, param_type=kt, is_array=False),
            ],
            body=[
                FprgComment(text=f"Map find iterator helper ({kt}) -> index or curSize (end)"),
                FprgDeclare(name=v_res, var_type="Integer"),
                FprgDeclare(name=v_i, var_type="Integer"),
                FprgAssign(variable=v_res, expression=p_size),
                FprgAssign(variable=v_i, expression="0"),
                FprgWhile(
                    expression=f"{v_i} < {p_size} AND {v_res} = {p_size}",
                    body=[
                        FprgIf(
                            expression=f"{p_keys}[{v_i}] = {p_key}",
                            then_branch=[FprgAssign(variable=v_res, expression=v_i)],
                            else_branch=[FprgAssign(variable=v_i, expression=f"{v_i} + 1")],
                        )
                    ],
                ),
            ],
        )

    def _build_map_count_helper(self, kt: str) -> FprgFunction:
        sc = self._new_helper_scope()
        hname = self.map_count_names[kt]
        p_keys = sc.allocate("keys")
        p_size = sc.allocate("curSize")
        p_key = sc.allocate("targetKey")
        v_res = sc.allocate("cnt")
        v_i = sc.allocate("i")
        return FprgFunction(
            name=hname,
            return_type="Integer",
            return_variable=v_res,
            parameters=[
                FprgParam(name=p_keys, param_type=kt, is_array=True),
                FprgParam(name=p_size, param_type="Integer", is_array=False),
                FprgParam(name=p_key, param_type=kt, is_array=False),
            ],
            body=[
                FprgComment(text=f"Map count helper ({kt}) -> 1 if key exists else 0"),
                FprgDeclare(name=v_res, var_type="Integer"),
                FprgDeclare(name=v_i, var_type="Integer"),
                FprgAssign(variable=v_res, expression="0"),
                FprgAssign(variable=v_i, expression="0"),
                FprgWhile(
                    expression=f"{v_i} < {p_size} AND {v_res} = 0",
                    body=[
                        FprgIf(
                            expression=f"{p_keys}[{v_i}] = {p_key}",
                            then_branch=[FprgAssign(variable=v_res, expression="1")],
                            else_branch=[FprgAssign(variable=v_i, expression=f"{v_i} + 1")],
                        )
                    ],
                ),
            ],
        )

    def _build_map_get_helper(self, kt: str, vt: str) -> FprgFunction:
        sc = self._new_helper_scope()
        hname = self.map_get_names[(kt, vt)]
        p_keys = sc.allocate("keys")
        p_vals = sc.allocate("vals")
        p_size = sc.allocate("curSize")
        p_key = sc.allocate("targetKey")
        v_res = sc.allocate("resVal")
        v_found = sc.allocate("found")
        v_i = sc.allocate("i")
        default_lit = CppTypeSpec("scalar", vt).default_literal()
        return FprgFunction(
            name=hname,
            return_type=vt,
            return_variable=v_res,
            parameters=[
                FprgParam(name=p_keys, param_type=kt, is_array=True),
                FprgParam(name=p_vals, param_type=vt, is_array=True),
                FprgParam(name=p_size, param_type="Integer", is_array=False),
                FprgParam(name=p_key, param_type=kt, is_array=False),
            ],
            body=[
                FprgComment(text=f"Map lookup helper ({kt} -> {vt}) returning default if absent"),
                FprgDeclare(name=v_res, var_type=vt),
                FprgDeclare(name=v_found, var_type="Boolean"),
                FprgDeclare(name=v_i, var_type="Integer"),
                FprgAssign(variable=v_res, expression=default_lit),
                FprgAssign(variable=v_found, expression="false"),
                FprgAssign(variable=v_i, expression="0"),
                FprgWhile(
                    expression=f"{v_i} < {p_size} AND NOT {v_found}",
                    body=[
                        FprgIf(
                            expression=f"{p_keys}[{v_i}] = {p_key}",
                            then_branch=[
                                FprgAssign(variable=v_res, expression=f"{p_vals}[{v_i}]"),
                                FprgAssign(variable=v_found, expression="true"),
                            ],
                            else_branch=[FprgAssign(variable=v_i, expression=f"{v_i} + 1")],
                        )
                    ],
                ),
            ],
        )

    def _build_map_set_helper(self, kt: str, vt: str, ordered: bool) -> FprgFunction:
        sc = self._new_helper_scope()
        hname = self.map_set_ord_names[(kt, vt)] if ordered else self.map_set_names[(kt, vt)]
        p_keys = sc.allocate("keys")
        p_vals = sc.allocate("vals")
        p_size = sc.allocate("curSize")
        p_key = sc.allocate("newKey")
        p_val = sc.allocate("newVal")
        v_next = sc.allocate("nextSize")
        v_idx = sc.allocate("foundIdx")
        v_i = sc.allocate("i")

        body: List[FprgStmt] = [
            FprgComment(text=f"{'Ordered ' if ordered else 'Unordered '}map upsert helper ({kt} -> {vt})"),
            FprgDeclare(name=v_next, var_type="Integer"),
            FprgDeclare(name=v_idx, var_type="Integer"),
            FprgDeclare(name=v_i, var_type="Integer"),
            FprgAssign(variable=v_idx, expression="-1"),
            FprgAssign(variable=v_i, expression="0"),
            FprgWhile(
                expression=f"{v_i} < {p_size} AND {v_idx} = -1",
                body=[
                    FprgIf(
                        expression=f"{p_keys}[{v_i}] = {p_key}",
                        then_branch=[FprgAssign(variable=v_idx, expression=v_i)],
                        else_branch=[FprgAssign(variable=v_i, expression=f"{v_i} + 1")],
                    )
                ],
            ),
        ]

        if not ordered:
            insert_branch: List[FprgStmt] = [
                FprgIf(
                    expression=f"{p_size} < Size({p_keys})",
                    then_branch=[
                        FprgAssign(variable=f"{p_keys}[{p_size}]", expression=p_key),
                        FprgAssign(variable=f"{p_vals}[{p_size}]", expression=p_val),
                        FprgAssign(variable=v_next, expression=f"{p_size} + 1"),
                    ],
                    else_branch=[
                        FprgOutput(
                            expression=f'"[Map Capacity Overflow] Increase --map-capacity (" & ToString(Size({p_keys})) & ")"',
                            newline=True,
                        ),
                        FprgAssign(variable=v_next, expression=p_size),
                    ],
                )
            ]
        else:
            v_pos = sc.allocate("insertPos")
            v_j = sc.allocate("shiftIdx")
            v_done = sc.allocate("posFound")
            body.append(FprgDeclare(name=v_pos, var_type="Integer"))
            body.append(FprgDeclare(name=v_j, var_type="Integer"))
            body.append(FprgDeclare(name=v_done, var_type="Boolean"))
            insert_branch = [
                FprgIf(
                    expression=f"{p_size} < Size({p_keys})",
                    then_branch=[
                        FprgAssign(variable=v_pos, expression=p_size),
                        FprgAssign(variable=v_done, expression="false"),
                        FprgAssign(variable=v_i, expression="0"),
                        FprgWhile(
                            expression=f"{v_i} < {p_size} AND NOT {v_done}",
                            body=[
                                FprgIf(
                                    expression=f"{p_key} < {p_keys}[{v_i}]",
                                    then_branch=[
                                        FprgAssign(variable=v_pos, expression=v_i),
                                        FprgAssign(variable=v_done, expression="true"),
                                    ],
                                    else_branch=[FprgAssign(variable=v_i, expression=f"{v_i} + 1")],
                                )
                            ],
                        ),
                        FprgFor(
                            variable=v_j,
                            start=p_size,
                            end=f"{v_pos} + 1",
                            direction="dec",
                            step="1",
                            body=[
                                FprgAssign(variable=f"{p_keys}[{v_j}]", expression=f"{p_keys}[{v_j} - 1]"),
                                FprgAssign(variable=f"{p_vals}[{v_j}]", expression=f"{p_vals}[{v_j} - 1]"),
                            ],
                        ),
                        FprgAssign(variable=f"{p_keys}[{v_pos}]", expression=p_key),
                        FprgAssign(variable=f"{p_vals}[{v_pos}]", expression=p_val),
                        FprgAssign(variable=v_next, expression=f"{p_size} + 1"),
                    ],
                    else_branch=[
                        FprgOutput(
                            expression=f'"[Map Capacity Overflow] Increase --map-capacity (" & ToString(Size({p_keys})) & ")"',
                            newline=True,
                        ),
                        FprgAssign(variable=v_next, expression=p_size),
                    ],
                )
            ]

        body.append(FprgIf(
            expression=f"{v_idx} <> -1",
            then_branch=[
                FprgAssign(variable=f"{p_vals}[{v_idx}]", expression=p_val),
                FprgAssign(variable=v_next, expression=p_size),
            ],
            else_branch=insert_branch,
        ))

        return FprgFunction(
            name=hname,
            return_type="Integer",
            return_variable=v_next,
            parameters=[
                FprgParam(name=p_keys, param_type=kt, is_array=True),
                FprgParam(name=p_vals, param_type=vt, is_array=True),
                FprgParam(name=p_size, param_type="Integer", is_array=False),
                FprgParam(name=p_key, param_type=kt, is_array=False),
                FprgParam(name=p_val, param_type=vt, is_array=False),
            ],
            body=body,
        )

    def _build_map_erase_helper(self, kt: str, vt: str) -> FprgFunction:
        sc = self._new_helper_scope()
        hname = self.map_erase_names[(kt, vt)]
        p_keys = sc.allocate("keys")
        p_vals = sc.allocate("vals")
        p_size = sc.allocate("curSize")
        p_key = sc.allocate("targetKey")
        v_next = sc.allocate("nextSize")
        v_idx = sc.allocate("foundIdx")
        v_i = sc.allocate("i")
        return FprgFunction(
            name=hname,
            return_type="Integer",
            return_variable=v_next,
            parameters=[
                FprgParam(name=p_keys, param_type=kt, is_array=True),
                FprgParam(name=p_vals, param_type=vt, is_array=True),
                FprgParam(name=p_size, param_type="Integer", is_array=False),
                FprgParam(name=p_key, param_type=kt, is_array=False),
            ],
            body=[
                FprgComment(text=f"Map erase-by-key helper ({kt} -> {vt})"),
                FprgDeclare(name=v_next, var_type="Integer"),
                FprgDeclare(name=v_idx, var_type="Integer"),
                FprgDeclare(name=v_i, var_type="Integer"),
                FprgAssign(variable=v_idx, expression="-1"),
                FprgAssign(variable=v_i, expression="0"),
                FprgWhile(
                    expression=f"{v_i} < {p_size} AND {v_idx} = -1",
                    body=[
                        FprgIf(
                            expression=f"{p_keys}[{v_i}] = {p_key}",
                            then_branch=[FprgAssign(variable=v_idx, expression=v_i)],
                            else_branch=[FprgAssign(variable=v_i, expression=f"{v_i} + 1")],
                        )
                    ],
                ),
                FprgIf(
                    expression=f"{v_idx} <> -1",
                    then_branch=[
                        FprgFor(
                            variable=v_i,
                            start=v_idx,
                            end=f"{p_size} - 2",
                            direction="inc",
                            step="1",
                            body=[
                                FprgAssign(variable=f"{p_keys}[{v_i}]", expression=f"{p_keys}[{v_i} + 1]"),
                                FprgAssign(variable=f"{p_vals}[{v_i}]", expression=f"{p_vals}[{v_i} + 1]"),
                            ],
                        ),
                        FprgAssign(variable=v_next, expression=f"{p_size} - 1"),
                    ],
                    else_branch=[FprgAssign(variable=v_next, expression=p_size)],
                ),
            ],
        )

    def _build_map_erase_at_helper(self, kt: str, vt: str) -> FprgFunction:
        sc = self._new_helper_scope()
        hname = self.map_erase_at_names[(kt, vt)]
        p_keys = sc.allocate("keys")
        p_vals = sc.allocate("vals")
        p_size = sc.allocate("curSize")
        p_idx = sc.allocate("targetIdx")
        v_next = sc.allocate("nextSize")
        v_i = sc.allocate("i")
        return FprgFunction(
            name=hname,
            return_type="Integer",
            return_variable=v_next,
            parameters=[
                FprgParam(name=p_keys, param_type=kt, is_array=True),
                FprgParam(name=p_vals, param_type=vt, is_array=True),
                FprgParam(name=p_size, param_type="Integer", is_array=False),
                FprgParam(name=p_idx, param_type="Integer", is_array=False),
            ],
            body=[
                FprgComment(text=f"Map erase-by-iterator helper ({kt} -> {vt})"),
                FprgDeclare(name=v_next, var_type="Integer"),
                FprgDeclare(name=v_i, var_type="Integer"),
                FprgIf(
                    expression=f"{p_idx} >= 0 AND {p_idx} < {p_size}",
                    then_branch=[
                        FprgFor(
                            variable=v_i,
                            start=p_idx,
                            end=f"{p_size} - 2",
                            direction="inc",
                            step="1",
                            body=[
                                FprgAssign(variable=f"{p_keys}[{v_i}]", expression=f"{p_keys}[{v_i} + 1]"),
                                FprgAssign(variable=f"{p_vals}[{v_i}]", expression=f"{p_vals}[{v_i} + 1]"),
                            ],
                        ),
                        FprgAssign(variable=v_next, expression=f"{p_size} - 1"),
                    ],
                    else_branch=[FprgAssign(variable=v_next, expression=p_size)],
                ),
            ],
        )

    def _build_str_set_char_helper(self) -> FprgFunction:
        sc = self._new_helper_scope()
        p_str = sc.allocate("srcStr")
        p_idx = sc.allocate("targetIdx")
        p_ch = sc.allocate("newCh")
        v_res = sc.allocate("outStr")
        v_i = sc.allocate("i")
        return FprgFunction(
            name=self.str_set_char_name,
            return_type="String",
            return_variable=v_res,
            parameters=[
                FprgParam(name=p_str, param_type="String", is_array=False),
                FprgParam(name=p_idx, param_type="Integer", is_array=False),
                FprgParam(name=p_ch, param_type="String", is_array=False),
            ],
            body=[
                FprgComment(text="Replace single character at targetIdx in a String"),
                FprgDeclare(name=v_res, var_type="String"),
                FprgDeclare(name=v_i, var_type="Integer"),
                FprgAssign(variable=v_res, expression='""'),
                FprgFor(
                    variable=v_i,
                    start="0",
                    end=f"Len({p_str}) - 1",
                    direction="inc",
                    step="1",
                    body=[
                        FprgIf(
                            expression=f"{v_i} = {p_idx}",
                            then_branch=[FprgAssign(variable=v_res, expression=f"{v_res} & {p_ch}")],
                            else_branch=[FprgAssign(variable=v_res, expression=f"{v_res} & Char({p_str}, {v_i})")],
                        )
                    ],
                ),
            ],
        )

    @staticmethod
    def _resolve_overload(candidates: List[CppFuncDef], arg_count: int) -> Optional[CppFuncDef]:
        if not candidates:
            return None
        for c in candidates:
            min_args = sum(1 for p in c.params if p.default_node is None)
            if min_args <= arg_count <= len(c.params):
                return c
        return candidates[0]

    def _extract_subscript_index(self, sub_node: Any, ctx: FunctionContext, pre: List[FprgStmt]) -> str:
        indices_n = sub_node.child_by_field_name("indices")
        if indices_n is not None:
            if indices_n.type == "subscript_argument_list" and indices_n.named_children:
                if len(indices_n.named_children) > 1:
                    self.warnings.error("Multi-dimensional subscript a[i, j] is not supported yet in Flowgorithm.", sub_node)
                return self._lower_expr(indices_n.named_children[0], ctx, pre)[0]
            return self._lower_expr(indices_n, ctx, pre)[0]
        idx_n = sub_node.child_by_field_name("index")
        if idx_n is not None:
            return self._lower_expr(idx_n, ctx, pre)[0]
        if len(sub_node.named_children) >= 2:
            sub_ch = sub_node.named_children[1]
            if sub_ch.type == "subscript_argument_list" and sub_ch.named_children:
                return self._lower_expr(sub_ch.named_children[0], ctx, pre)[0]
            return self._lower_expr(sub_ch, ctx, pre)[0]
        return "0"

    def _extract_cpp_string_value(self, snode: Any) -> str:
        if snode.type == "concatenated_string":
            return "".join(self._extract_cpp_string_value(ch) for ch in snode.named_children)
        raw = node_text(snode).strip()
        if raw.startswith('R"') and raw.endswith('"'):
            inner = raw[2:-1]
            delim, content = inner.split("(", 1)
            return content[: -(len(delim) + 1)]
        q_start, q_end = raw.find('"'), raw.rfind('"')
        if q_start != -1 and q_end > q_start:
            return decode_cpp_escapes(raw[q_start + 1 : q_end])
        return raw

    @staticmethod
    def _flatten_stream_chain(node: Any, op_sym: str) -> List[Any]:
        if node.type == "binary_expression":
            op_node = node.child_by_field_name("operator")
            op_txt = node_text(op_node).strip() if op_node is not None else ""
            if not op_txt:
                for ch in node.children:
                    if not ch.is_named and node_text(ch).strip() == op_sym:
                        op_txt = op_sym
                        break
            if op_txt == op_sym:
                return CppToFlowgorithmMapper._flatten_stream_chain(node.child_by_field_name("left"), op_sym) + [
                    node.child_by_field_name("right")
                ]
        return [node]

    @staticmethod
    def _binary_op_str(bnode: Any) -> str:
        op_n = bnode.child_by_field_name("operator")
        if op_n is not None:
            return node_text(op_n).strip()
        for ch in bnode.children:
            if not ch.is_named and node_text(ch).strip():
                return node_text(ch).strip()
        return "+"

    @staticmethod
    def _assign_op_str(anode: Any) -> str:
        op_n = anode.child_by_field_name("operator")
        if op_n is not None:
            return node_text(op_n).strip()
        for ch in anode.children:
            if not ch.is_named and "=" in node_text(ch):
                return node_text(ch).strip()
        return "="

    @staticmethod
    def _unary_op_str(unode: Any) -> str:
        op_n = unode.child_by_field_name("operator")
        if op_n is not None:
            return node_text(op_n).strip()
        for ch in unode.children:
            if not ch.is_named and node_text(ch).strip():
                return node_text(ch).strip()
        return "-"

    def _has_early_return(self, body_node: Any) -> bool:
        if body_node is None:
            return False
        stmts = [c for c in body_node.named_children if c.type != "comment"]
        for idx, st in enumerate(stmts):
            is_last = (idx == len(stmts) - 1)
            if st.type == "return_statement" and not is_last:
                return True
            if st.type == "if_statement":
                if not is_last and self._contains_return(st):
                    return True
                cons = st.child_by_field_name("consequence")
                alt = st.child_by_field_name("alternative")
                if cons and cons.type == "compound_statement" and self._has_early_return(cons):
                    return True
                if alt:
                    inner = alt.named_children[0] if (alt.type == "else_clause" and alt.named_children) else alt
                    if inner.type == "compound_statement" and self._has_early_return(inner):
                        return True
            elif st.type in ("while_statement", "do_statement", "for_statement", "for_range_loop", "switch_statement", "compound_statement"):
                if self._contains_return(st):
                    return True
        return False

    def _contains_return(self, node: Any) -> bool:
        if node is None:
            return False
        return node.type == "return_statement" or any(self._contains_return(ch) for ch in node.named_children)

    def _scan_loop_jumps(self, node: Any, treat_return_as_continue: bool = False) -> Tuple[bool, bool, bool]:
        has_b, has_c, has_r = False, False, False

        def walk(n: Any, in_switch: bool) -> None:
            nonlocal has_b, has_c, has_r
            if n is None:
                return
            t = n.type
            if t == "return_statement":
                if treat_return_as_continue:
                    has_c = True
                else:
                    has_r = True
                return
            if t == "break_statement":
                if not in_switch:
                    has_b = True
                return
            if t == "continue_statement":
                has_c = True
                return
            if t in ("while_statement", "do_statement", "for_statement", "for_range_loop"):
                if self._contains_return(n):
                    if treat_return_as_continue:
                        has_c = True
                    else:
                        has_r = True
                return
            if t == "switch_statement":
                for ch in n.named_children:
                    walk(ch, True)
                return
            for ch in n.named_children:
                walk(ch, in_switch)

        walk(node, False)
        return has_b, has_c, has_r

    def _contains_switch_break(self, node: Any) -> bool:
        if node is None:
            return False
        if node.type == "break_statement":
            return True
        if node.type in ("while_statement", "do_statement", "for_statement", "for_range_loop", "switch_statement"):
            return False
        return any(self._contains_switch_break(ch) for ch in node.named_children)

    def _stmt_may_jump(self, node: Any) -> bool:
        if node is None:
            return False
        t = node.type
        if t in ("return_statement", "break_statement", "continue_statement"):
            return True
        if t in ("while_statement", "do_statement", "for_statement", "for_range_loop"):
            return self._contains_return(node)
        if t == "switch_statement":
            return self._contains_return(node) or self._contains_continue_outside_loops(node)
        return any(self._stmt_may_jump(ch) for ch in node.named_children)

    def _contains_continue_outside_loops(self, node: Any) -> bool:
        if node is None:
            return False
        if node.type == "continue_statement":
            return True
        if node.type in ("while_statement", "do_statement", "for_statement", "for_range_loop"):
            return False
        return any(self._contains_continue_outside_loops(ch) for ch in node.named_children)


# ==============================================================================
# 6. FLOWGORITHM XML WRITER & PRE-SAVE VALIDATOR
# ==============================================================================

class FprgXmlWriter:
    """Serializes FprgProgram to Flowgorithm's .fprg XML format."""

    @staticmethod
    def _encode_audit_attr(author: str, host: str, dt: datetime.datetime, edit_count: Optional[int] = None) -> str:
        date_part = dt.strftime("%Y-%m-%d")
        time_part = f'"{dt.strftime("%I:%M:%S %p")}"'
        payload = f"{author};{host};{date_part};{time_part}"
        if edit_count is not None:
            payload += f";{edit_count}"
        checksum = sum(ord(ch) for ch in payload)
        full = f"{payload};{checksum}"
        return base64.b64encode(full.encode("utf-8")).decode("ascii")

    def to_xml_string(self, program: FprgProgram) -> str:
        now = datetime.datetime.now()
        try:
            host = socket.gethostname() or "WORKSTATION"
        except Exception:
            host = "WORKSTATION"

        root = ET.Element("flowgorithm", {"fileversion": program.fileversion})
        attrs_el = ET.SubElement(root, "attributes")
        metadata = [
            ("name", program.name),
            ("authors", program.authors),
            ("about", program.about),
            ("saved", now.strftime("%Y-%m-%d %I:%M:%S %p")),
            ("created", self._encode_audit_attr(program.authors, host, now, None)),
            ("edited", self._encode_audit_attr(program.authors, host, now, 1)),
        ]
        for k, v in metadata:
            ET.SubElement(attrs_el, "attribute", {"name": k, "value": v})

        for fn in program.functions:
            fn_el = ET.SubElement(root, "function", {
                "name": fn.name,
                "type": fn.return_type,
                "variable": fn.return_variable if fn.return_type != "None" else "",
            })
            params_el = ET.SubElement(fn_el, "parameters")
            for p in fn.parameters:
                ET.SubElement(params_el, "parameter", {
                    "name": p.name,
                    "type": p.param_type,
                    "array": "True" if p.is_array else "False",
                })
            body_el = ET.SubElement(fn_el, "body")
            self._append_stmts(body_el, fn.body)

        ET.indent(root, space="    ")
        xml_body = ET.tostring(root, encoding="unicode")
        return f'<?xml version="1.0"?>\n{xml_body}\n'

    def _append_stmts(self, parent: ET.Element, stmts: List[FprgStmt]) -> None:
        for st in stmts:
            if isinstance(st, FprgDeclare):
                ET.SubElement(parent, "declare", {
                    "name": st.name,
                    "type": st.var_type,
                    "array": "True" if st.is_array else "False",
                    "size": st.size if st.is_array else "",
                })
            elif isinstance(st, FprgAssign):
                ET.SubElement(parent, "assign", {"variable": st.variable, "expression": st.expression})
            elif isinstance(st, FprgInput):
                ET.SubElement(parent, "input", {"variable": st.variable})
            elif isinstance(st, FprgOutput):
                ET.SubElement(parent, "output", {
                    "expression": st.expression,
                    "newline": "True" if st.newline else "False",
                })
            elif isinstance(st, FprgCall):
                ET.SubElement(parent, "call", {"expression": st.expression})
            elif isinstance(st, FprgIf):
                if_el = ET.SubElement(parent, "if", {"expression": st.expression})
                then_el = ET.SubElement(if_el, "then")
                self._append_stmts(then_el, st.then_branch)
                else_el = ET.SubElement(if_el, "else")
                self._append_stmts(else_el, st.else_branch)
            elif isinstance(st, FprgWhile):
                w_el = ET.SubElement(parent, "while", {"expression": st.expression})
                self._append_stmts(w_el, st.body)
            elif isinstance(st, FprgDo):
                d_el = ET.SubElement(parent, "do", {"expression": st.expression})
                self._append_stmts(d_el, st.body)
            elif isinstance(st, FprgFor):
                f_el = ET.SubElement(parent, "for", {
                    "variable": st.variable,
                    "start": st.start,
                    "end": st.end,
                    "direction": st.direction,
                    "step": st.step,
                })
                self._append_stmts(f_el, st.body)
            elif isinstance(st, FprgComment):
                ET.SubElement(parent, "comment", {"text": st.text})
            else:
                raise TypeError(f"Unsupported IR statement node: {type(st)}")


class FprgValidationError(Exception):
    """Raised when generated XML violates Flowgorithm's schema or prescanner rules."""


class FprgValidator:
    """Validates well-formedness, Flowgorithm XML schema, identifier rules, and declarations."""

    ALLOWED_STMT_TAGS = {
        "declare", "assign", "input", "output", "call",
        "if", "while", "do", "for", "comment", "breakpoint",
    }

    def validate(self, xml_string: str) -> None:
        try:
            root = ET.fromstring(xml_string)
        except ET.ParseError as exc:
            raise FprgValidationError(f"Generated XML is not well-formed: {exc}") from exc

        if root.tag != "flowgorithm" or not root.attrib.get("fileversion"):
            raise FprgValidationError("Root element must be <flowgorithm fileversion='...'>.")

        children = list(root)
        if not children or children[0].tag != "attributes":
            raise FprgValidationError("First child of <flowgorithm> must be <attributes>.")

        funcs = children[1:]
        if not funcs:
            raise FprgValidationError("Flowchart must contain at least <function name='Main'>.")
        for f in funcs:
            if f.tag != "function":
                raise FprgValidationError(f"Unexpected element <{f.tag}> under <flowgorithm>.")

        main_fn = funcs[0]
        if (
            main_fn.attrib.get("name") != "Main"
            or main_fn.attrib.get("type") != "None"
            or main_fn.attrib.get("variable") != ""
        ):
            raise FprgValidationError("First function must be Main with type='None' and variable=''.")

        seen_fn_lower: Set[str] = set()
        for idx, fn_el in enumerate(funcs):
            fname = fn_el.attrib.get("name", "")
            ftype = fn_el.attrib.get("type", "")
            fvar = fn_el.attrib.get("variable", "")
            self._check_id(fname, allow_main=(idx == 0), context="function name")
            if fname.lower() in seen_fn_lower:
                raise FprgValidationError(f"Duplicate function name (case-insensitive): '{fname}'.")
            seen_fn_lower.add(fname.lower())

            if ftype not in FLOWGORITHM_RETURN_TYPES:
                raise FprgValidationError(f"Invalid return type '{ftype}' on function '{fname}'.")
            if ftype == "None" and fvar != "":
                raise FprgValidationError(f"Void function '{fname}' must have variable=''.")
            if ftype != "None":
                self._check_id(fvar, allow_main=False, context=f"return variable of {fname}")

        for fn_el in funcs:
            self._validate_function(fn_el, seen_fn_lower)

    def _check_id(self, ident: str, allow_main: bool, context: str) -> None:
        if not VALID_FPRG_ID_RE.match(ident):
            raise FprgValidationError(
                f"Illegal Flowgorithm identifier '{ident}' in {context} (must match [A-Za-z][A-Za-z0-9]* with no underscores)."
            )
        low = ident.lower()
        if low == "main" and allow_main:
            return
        if low in FLOWGORITHM_RESERVED:
            raise FprgValidationError(f"Identifier '{ident}' in {context} collides with Flowgorithm reserved word.")

    def _validate_function(self, fn_el: ET.Element, all_fn_lower: Set[str]) -> None:
        fname = fn_el.attrib["name"]
        ftype = fn_el.attrib["type"]
        fvar = fn_el.attrib["variable"]
        params_el = fn_el.find("parameters")
        body_el = fn_el.find("body")
        if params_el is None or body_el is None:
            raise FprgValidationError(f"Function '{fname}' is missing <parameters> or <body>.")

        declared: Dict[str, Tuple[str, bool]] = {}
        for p_el in params_el:
            if p_el.tag != "parameter":
                raise FprgValidationError(f"Unexpected tag <{p_el.tag}> inside <parameters> of '{fname}'.")
            pname = p_el.attrib.get("name", "")
            ptype = p_el.attrib.get("type", "")
            parr = p_el.attrib.get("array", "")
            self._check_id(pname, allow_main=False, context=f"parameter in {fname}")
            if pname.lower() in declared:
                raise FprgValidationError(f"Duplicate parameter '{pname}' in '{fname}'.")
            if pname.lower() in all_fn_lower:
                raise FprgValidationError(f"Parameter '{pname}' in '{fname}' collides with a function name.")
            if ptype not in FLOWGORITHM_TYPES or parr not in ("True", "False") or "size" in p_el.attrib:
                raise FprgValidationError(f"Invalid attributes on <parameter name='{pname}'> in '{fname}'.")
            declared[pname.lower()] = (ptype, parr == "True")

        self._validate_block(body_el, declared, all_fn_lower, fname)

        if ftype != "None":
            if fvar.lower() not in declared:
                raise FprgValidationError(f"Return variable '{fvar}' must be declared inside <body> of '{fname}'.")
            rv_type, rv_arr = declared[fvar.lower()]
            if rv_type != ftype or rv_arr:
                raise FprgValidationError(f"Return variable '{fvar}' in '{fname}' must be a scalar of type '{ftype}'.")

    def _validate_block(
        self,
        block_el: ET.Element,
        declared: Dict[str, Tuple[str, bool]],
        all_fn_lower: Set[str],
        fname: str,
    ) -> None:
        for st in block_el:
            tag = st.tag
            if tag not in self.ALLOWED_STMT_TAGS:
                raise FprgValidationError(f"Illegal statement tag <{tag}> in '{fname}'.")
            if tag == "declare":
                names = [x.strip() for x in st.attrib.get("name", "").split(",") if x.strip()]
                vtype = st.attrib.get("type", "")
                arr = st.attrib.get("array", "")
                sz = st.attrib.get("size", "")
                if not names or vtype not in FLOWGORITHM_TYPES or arr not in ("True", "False"):
                    raise FprgValidationError(f"Malformed <declare> in '{fname}'.")
                is_arr = (arr == "True")
                if (is_arr and not sz.strip()) or (not is_arr and sz != ""):
                    raise FprgValidationError(f"Invalid array size attribute on <declare name='{names}'> in '{fname}'.")
                for nm in names:
                    self._check_id(nm, allow_main=False, context=f"<declare> in {fname}")
                    if nm.lower() in declared:
                        raise FprgValidationError(f"Duplicate declaration of '{nm}' in '{fname}'.")
                    if nm.lower() in all_fn_lower:
                        raise FprgValidationError(f"Variable '{nm}' in '{fname}' collides with a function name.")
                    declared[nm.lower()] = (vtype, is_arr)
            elif tag in ("assign", "input"):
                var = st.attrib.get("variable", "").strip()
                if not var or (tag == "assign" and not st.attrib.get("expression", "").strip()):
                    raise FprgValidationError(f"Malformed <{tag}> in '{fname}'.")
                base = var.split("[", 1)[0].strip().lower()
                if base not in declared:
                    raise FprgValidationError(f"<{tag}> references undeclared variable '{var}' in '{fname}'.")
            elif tag == "output":
                if not st.attrib.get("expression", "").strip() or st.attrib.get("newline") not in ("True", "False"):
                    raise FprgValidationError(f"Malformed <output> in '{fname}'.")
            elif tag == "call":
                if not st.attrib.get("expression", "").strip():
                    raise FprgValidationError(f"Empty <call> expression in '{fname}'.")
            elif tag == "if":
                if not st.attrib.get("expression", "").strip():
                    raise FprgValidationError(f"Empty <if> condition in '{fname}'.")
                ch = list(st)
                if len(ch) != 2 or ch[0].tag != "then" or ch[1].tag != "else":
                    raise FprgValidationError(f"<if> in '{fname}' must contain exact children <then> and <else>.")
                self._validate_block(ch[0], declared, all_fn_lower, fname)
                self._validate_block(ch[1], declared, all_fn_lower, fname)
            elif tag in ("while", "do"):
                if not st.attrib.get("expression", "").strip():
                    raise FprgValidationError(f"Empty <{tag}> condition in '{fname}'.")
                self._validate_block(st, declared, all_fn_lower, fname)
            elif tag == "for":
                fvar = st.attrib.get("variable", "").strip()
                if fvar.lower() not in declared or declared[fvar.lower()][1]:
                    raise FprgValidationError(f"<for> variable '{fvar}' must be a declared scalar in '{fname}'.")
                if (
                    not st.attrib.get("start", "").strip()
                    or not st.attrib.get("end", "").strip()
                    or st.attrib.get("direction") not in ("inc", "dec")
                    or not st.attrib.get("step", "").strip()
                ):
                    raise FprgValidationError(f"Malformed <for> attributes in '{fname}'.")
                self._validate_block(st, declared, all_fn_lower, fname)
            elif tag == "comment":
                if "text" not in st.attrib:
                    raise FprgValidationError(f"<comment> missing text attribute in '{fname}'.")


# ==============================================================================
# 7. PUBLIC CONVERSION PIPELINE & CLI ENTRY POINT
# ==============================================================================

def convert_cpp_ast_to_fprg_xml(
    root_node: Any,
    program_name: str = "ConvertedProgram",
    max_objects: int = 128,
    vector_capacity: int = 128,
    map_capacity: int = 128,
    fileversion: str = "4.2",
    allow_unsupported: bool = False,
) -> Tuple[str, List[Diagnostic]]:
    """Convert a parsed tree-sitter C++ root AST node into validated .fprg XML."""
    diagnostics = DiagnosticCollector()
    extractor = CppAstExtractor(diagnostics)
    unit = extractor.extract(root_node)

    mapper = CppToFlowgorithmMapper(
        unit=unit,
        warnings=diagnostics,
        program_name=program_name,
        max_objects=max_objects,
        vector_capacity=vector_capacity,
        map_capacity=map_capacity,
    )
    program = mapper.build_program()
    program.fileversion = fileversion

    if diagnostics.errors and not allow_unsupported:
        raise UnsupportedFeatureError(diagnostics.errors, diagnostics.warnings)

    writer = FprgXmlWriter()
    xml_output = writer.to_xml_string(program)

    validator = FprgValidator()
    validator.validate(xml_output)
    return xml_output, diagnostics.diagnostics


def convert_cpp_file(
    input_path: Path,
    output_path: Path,
    max_objects: int = 128,
    vector_capacity: int = 128,
    map_capacity: int = 128,
    fileversion: str = "4.2",
    allow_unsupported: bool = False,
) -> List[Diagnostic]:
    """Parse a .cpp file, convert to Flowgorithm XML, validate, and save."""
    source_bytes = input_path.read_bytes()
    tree = parse_cpp_with_treesitter(source_bytes)
    prog_name = to_camel_identifier(input_path.stem, fallback="Program")

    xml_output, diagnostics = convert_cpp_ast_to_fprg_xml(
        root_node=tree.root_node,
        program_name=prog_name,
        max_objects=max_objects,
        vector_capacity=vector_capacity,
        map_capacity=map_capacity,
        fileversion=fileversion,
        allow_unsupported=allow_unsupported,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(xml_output, encoding="utf-8")
    return diagnostics


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cpp2fprg.py",
        description="Convert a C++ source file (.cpp) into a validated Flowgorithm flowchart (.fprg).",
    )
    parser.add_argument("input", type=Path, help="Path to input C++ source file (.cpp)")
    parser.add_argument("-o", "--output", type=Path, required=True, help="Path to output Flowgorithm file (.fprg)")
    parser.add_argument(
        "--max-objects",
        type=int,
        default=128,
        help="Maximum instances per C++ class in parallel-array stores (default: 128)",
    )
    parser.add_argument(
        "--vector-capacity",
        type=int,
        default=128,
        help="Initial capacity allocated for std::vector backing arrays (default: 128)",
    )
    parser.add_argument(
        "--map-capacity",
        type=int,
        default=128,
        help="Initial capacity allocated for std::map / std::unordered_map backing arrays (default: 128)",
    )
    parser.add_argument(
        "--file-version",
        type=str,
        default="4.2",
        help="Flowgorithm XML fileversion attribute (default: 4.2)",
    )
    parser.add_argument(
        "--best-effort",
        action="store_true",
        help="Continue writing .fprg even if unsupported C++ features are reported as [ERROR].",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if not args.input.is_file():
        print(f"[ERROR] Input file not found: {args.input}", file=sys.stderr)
        return 1
    if args.max_objects < 1 or args.vector_capacity < 1 or args.map_capacity < 1:
        print("[ERROR] --max-objects, --vector-capacity, and --map-capacity must be >= 1.", file=sys.stderr)
        return 1

    try:
        diagnostics = convert_cpp_file(
            input_path=args.input,
            output_path=args.output,
            max_objects=args.max_objects,
            vector_capacity=args.vector_capacity,
            map_capacity=args.map_capacity,
            fileversion=args.file_version,
            allow_unsupported=args.best_effort,
        )
    except UnsupportedFeatureError as exc:
        for d in exc.errors:
            print(d.format(), file=sys.stderr)
        for w in exc.warnings:
            print(w.format(), file=sys.stderr)
        print(
            f"Conversion aborted: {len(exc.errors)} unsupported C++ feature(s) found.",
            file=sys.stderr,
        )
        return 1
    except (RuntimeError, FprgValidationError, OSError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    for d in diagnostics:
        print(d.format(), file=sys.stderr)

    err_count = sum(1 for d in diagnostics if d.severity == "ERROR")
    warn_count = sum(1 for d in diagnostics if d.severity == "WARNING")
    print(
        f"Successfully converted '{args.input}' -> '{args.output}' "
        f"({err_count} error(s), {warn_count} warning(s))."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
