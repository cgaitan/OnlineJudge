"""
Programming languages supported by the judge: the single source of truth.

Each entry of ``languages`` (bottom of this file) is sent as is to the frontend
(``/api/languages``) and, through ``config``, to JudgeServer with every submission.

To add or change a language:
1. Install its toolchain in ``allinone/Dockerfile`` at the path the commands use.
2. Write a ``_<lang>_lang_config`` dict (template, compile, run) and add an entry
   to ``languages`` with ``name``, ``description`` (shown to users, put the version
   there), ``content_type`` (CodeMirror mode), ``tags`` and optionally ``spj``.
3. ``name`` is stored in problems and submissions: never rename an existing one.
4. Tags drive profile policies (``account/profiles.py``): ``icpc`` marks languages
   allowed by ICPC rules.
Nothing is cached in the database: a restart picks up changes. See .ai/projects/EXTENDING.md.
"""
from account.profiles import LanguageTag
from problem.models import ProblemIOMode


default_env = ["LANG=en_US.UTF-8", "LANGUAGE=en_US:en", "LC_ALL=en_US.UTF-8"]

_c_lang_config = {
    "template": """//PREPEND BEGIN
#include <stdio.h>
//PREPEND END

//TEMPLATE BEGIN
int add(int a, int b) {
  // code
}
//TEMPLATE END

//APPEND BEGIN
int main() {
  printf("%d\n", add(1, 2));
  return 0;
}
//APPEND END""",
    "compile": {
        "src_name": "main.c",
        "exe_name": "main",
        "max_cpu_time": 3000,
        "max_real_time": 10000,
        "max_memory": 256 * 1024 * 1024,
        "compile_command": "/usr/bin/gcc -DONLINE_JUDGE -O2 -w -fmax-errors=3 -std=gnu11 {src_path} -lm -o {exe_path}",
    },
    "run": {
        "command": "{exe_path}",
        "seccomp_rule": {ProblemIOMode.standard: "c_cpp", ProblemIOMode.file: "c_cpp_file_io"},
        "env": default_env
    }
}

_c_lang_spj_compile = {
    "src_name": "spj-{spj_version}.c",
    "exe_name": "spj-{spj_version}",
    "max_cpu_time": 3000,
    "max_real_time": 10000,
    "max_memory": 1024 * 1024 * 1024,
    "compile_command": "/usr/bin/gcc -DONLINE_JUDGE -O2 -w -fmax-errors=3 -std=gnu11 {src_path} -lm -o {exe_path}"
}

_c_lang_spj_config = {
    "exe_name": "spj-{spj_version}",
    "command": "{exe_path} {in_file_path} {user_out_file_path}",
    "seccomp_rule": "c_cpp"
}

_cpp_lang_config = {
    "template": """//PREPEND BEGIN
#include <iostream>
//PREPEND END

//TEMPLATE BEGIN
int add(int a, int b) {
  // code
}
//TEMPLATE END

//APPEND BEGIN
int main() {
  std::cout << add(1, 2) << std::endl;
  return 0;
}
//APPEND END""",
    "compile": {
        "src_name": "main.cpp",
        "exe_name": "main",
        "max_cpu_time": 10000,
        "max_real_time": 20000,
        "max_memory": 1024 * 1024 * 1024,
        "compile_command": "/usr/bin/g++ -DONLINE_JUDGE -O2 -w -fmax-errors=3 -std=gnu++20 {src_path} -lm -o {exe_path}",
    },
    "run": {
        "command": "{exe_path}",
        "seccomp_rule": {ProblemIOMode.standard: "c_cpp", ProblemIOMode.file: "c_cpp_file_io"},
        "env": default_env
    }
}

_cpp_lang_spj_compile = {
    "src_name": "spj-{spj_version}.cpp",
    "exe_name": "spj-{spj_version}",
    "max_cpu_time": 10000,
    "max_real_time": 20000,
    "max_memory": 1024 * 1024 * 1024,
    "compile_command": "/usr/bin/g++ -DONLINE_JUDGE -O2 -w -fmax-errors=3 -std=gnu++20 {src_path} -lm -o {exe_path}"
}

_cpp_lang_spj_config = {
    "exe_name": "spj-{spj_version}",
    "command": "{exe_path} {in_file_path} {user_out_file_path}",
    "seccomp_rule": "c_cpp"
}

_java_lang_config = {
    "template": """//PREPEND BEGIN
class Main {
//PREPEND END

//TEMPLATE BEGIN
  static int add(int a, int b) {
    // code
  }
//TEMPLATE END

//APPEND BEGIN
  public static void main(String [] args) {
    System.out.println(add(1, 2));
  }
}
//APPEND END""",
    "compile": {
        "src_name": "Main.java",
        "exe_name": "Main",
        "max_cpu_time": 5000,
        "max_real_time": 10000,
        "max_memory": -1,
        "compile_command": "/usr/bin/javac {src_path} -d {exe_dir}"
    },
    "run": {
        "command": "/usr/bin/java -cp {exe_dir} -XX:MaxRAM={max_memory}k Main",
        # Allows everything but sockets (Judger/src/rules/java.c, repo cgaitan/Judger)
        "seccomp_rule": "java",
        "env": default_env,
        "memory_limit_check_only": 1
    }
}

_kotlin_lang_config = {
    "template": """//PREPEND BEGIN
//PREPEND END

//TEMPLATE BEGIN
fun add(a: Int, b: Int): Int {
  // code
}
//TEMPLATE END

//APPEND BEGIN
fun main() {
  println(add(1, 2))
}
//APPEND END""",
    "compile": {
        "src_name": "Main.kt",
        "exe_name": "main.jar",
        "max_cpu_time": 20000,
        "max_real_time": 30000,
        "max_memory": -1,
        # kotlinc runs on the JDK (ICPC: Kotlin 1.9.24). -include-runtime makes a jar that needs no library path
        "compile_command": "/usr/bin/kotlinc {src_path} -include-runtime -d {exe_path}",
        "env": ["JAVA_HOME=/opt/java/openjdk"] + default_env
    },
    "run": {
        "command": "/usr/bin/java -XX:MaxRAM={max_memory}k -jar {exe_path}",
        # Same as Java: everything but sockets (Judger/src/rules/java.c)
        "seccomp_rule": "java",
        "env": default_env,
        "memory_limit_check_only": 1
    }
}

_py3_lang_config = {
    "template": """//PREPEND BEGIN
//PREPEND END

//TEMPLATE BEGIN
def add(a, b):
  # code

//TEMPLATE END

//APPEND BEGIN
print(add(1, 2))
//APPEND END""",
    "compile": {
        "src_name": "solution.py",
        "exe_name": "solution.py",
        "max_cpu_time": 3000,
        "max_real_time": 10000,
        "max_memory": 512 * 1024 * 1024,
        "compile_command": "/usr/bin/pypy3 -m py_compile {src_path}",
    },
    "run": {
        # PyPy (ICPC uses PyPy3, not CPython). Its GC reserves address space up front,
        # so the memory limit is checked on peak usage instead of enforced with RLIMIT_AS.
        "command": "/usr/bin/pypy3 -BS {exe_path}",
        "seccomp_rule": "general",
        "env": default_env,
        "memory_limit_check_only": 1
    }
}

_go_lang_config = {
    "template": """//PREPEND BEGIN
package main

import "fmt"
//PREPEND END

//TEMPLATE BEGIN
func add(a int, b int) int {
	// code
}
//TEMPLATE END

//APPEND BEGIN
func main() {
	fmt.Println(add(1, 2))
}
//APPEND END""",
    "compile": {
        "src_name": "main.go",
        "exe_name": "main",
        "max_cpu_time": 3000,
        "max_real_time": 5000,
        "max_memory": 1024 * 1024 * 1024,
        "compile_command": "/usr/bin/go build -o {exe_path} {src_path}",
        "env": ["GOCACHE=/tmp", "GOPATH=/tmp", "GOMAXPROCS=1"] + default_env
    },
    "run": {
        "command": "{exe_path}",
        "seccomp_rule": "golang",
        "env": ["GOMAXPROCS=1"] + default_env,
        "memory_limit_check_only": 1
    }
}

_node_lang_config = {
    "template": """//PREPEND BEGIN
//PREPEND END

//TEMPLATE BEGIN
function add(a, b) {
  // code
}
//TEMPLATE END

//APPEND BEGIN
console.log(add(1, 2))
//APPEND END""",
    "compile": {
        "src_name": "main.js",
        "exe_name": "main.js",
        "max_cpu_time": 3000,
        "max_real_time": 5000,
        "max_memory": 1024 * 1024 * 1024,
        "compile_command": "/usr/bin/node --check {src_path}",
        "env": default_env
    },
    "run": {
        "command": "/usr/bin/node {exe_path}",
        "seccomp_rule": "node",
        "env": default_env,
        "memory_limit_check_only": 1
    }
}

# Versions follow the ICPC World Finals programming environment (checked 2026-12-05:
# GCC 13.2 gnu11/gnu++20, OpenJDK 21, PyPy3 7.3.x / Python 3.9). Golang and JavaScript
# are not ICPC languages; Golang is kept at the latest stable release.
_ICPC = [LanguageTag.ICPC]

languages = [
    {"config": _c_lang_config, "name": "C", "description": "GCC 13 (gnu11)", "content_type": "text/x-csrc",
     "tags": _ICPC, "spj": {"compile": _c_lang_spj_compile, "config": _c_lang_spj_config}},
    {"config": _cpp_lang_config, "name": "C++", "description": "GCC 13 (gnu++20)", "content_type": "text/x-c++src",
     "tags": _ICPC, "spj": {"compile": _cpp_lang_spj_compile, "config": _cpp_lang_spj_config}},
    {"config": _java_lang_config, "name": "Java", "description": "OpenJDK 21 (Temurin)", "content_type": "text/x-java",
     "tags": _ICPC},
    {"config": _kotlin_lang_config, "name": "Kotlin", "description": "Kotlin 1.9.24 (JVM 21)", "content_type": "text/x-kotlin",
     "tags": _ICPC},
    # Name kept as "Python3": it is stored in problems and submissions
    {"config": _py3_lang_config, "name": "Python3", "description": "PyPy3 7.3 (Python 3.9)", "content_type": "text/x-python",
     "tags": _ICPC},
    {"config": _go_lang_config, "name": "Golang", "description": "Golang 1.27", "content_type": "text/x-go",
     "tags": []},
    {"config": _node_lang_config, "name": "JavaScript", "description": "Node.js 20", "content_type": "text/javascript",
     "tags": []},
]


def get_language(name):
    return next((item for item in languages if item["name"] == name), None)


def languages_for_user(user):
    """Languages the user may submit in, according to their profile (all of them for anonymous users)."""
    if not user.is_authenticated:
        return list(languages)
    profile = user.get_profile()
    return [item for item in languages if profile.allows_language(item)]


def is_language_allowed(user, name):
    language = get_language(name)
    return language is not None and user.get_profile().allows_language(language)
