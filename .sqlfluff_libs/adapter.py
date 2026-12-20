"""Stub for adapter.dispatch so dispatched macros render during linting."""


def dispatch(macro_name, macro_namespace=None):
    def render(*args, **kwargs):
        # first argument is a SQL expression, the rest are string literals
        rendered = [str(args[0])] + [f"'{a}'" for a in args[1:]] if args else []
        return f"{macro_name}({', '.join(rendered)})"

    return render
