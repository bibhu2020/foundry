if [[ -n "${ZSH_VERSION:-}" ]]; then
    if [[ "${ZSH_EVAL_CONTEXT:-}" != *:file ]]; then
        print -u2 -- "Activate the project environment with: source ${0:A:h}/activate.sh"
        exit 1
    fi
    _activate_script_dir="${${(%):-%N}:A:h}"
else
    if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
        printf 'Activate the project environment with: source "%s/activate.sh"\n' "$(cd -- "$(dirname -- "$0")" && pwd)" >&2
        exit 1
    fi
    _activate_script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
fi

source "$_activate_script_dir/.venv/bin/activate"
unset _activate_script_dir
