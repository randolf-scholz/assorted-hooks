# check-signatures

AST-based linting rules for function signatures. `self` and `cls` are treated as positional-only in methods.

1. Arguments before `*args` must be positional-only.\
   **Example:** use `def f(x, /, *args)` instead of `def f(x, *args)`.
2. Functions must not have too many arguments that can be passed by position.\
   **Example:** use `def f(a, b, *, c, d)` instead of `def f(a, b, c, d)`.
3. Dunder methods must use positional-only arguments.\
   **Example:** use `def __eq__(self, other, /)` instead of `def __eq__(self, other)`.\
   Methods that can receive keyword arguments are exempt: `__array__`, `__call__`, `__dataframe__`, `__init__`,
   `__init_subclass__`, `__new__`, `__prepare__` and `__replace__`.

`__post_init__` is never checked.

## Additional Arguments

- `--max-positional-args N`: number of allowed positional arguments, not counting `self` and `cls`. (default: `3`)
- `--[no-]check-dunder-positional-only`: check that dunder methods use positional-only arguments. (default: `True`)
- `--exclude-names NAME`: skip functions with this name. Can be repeated.
- `--exclude-decorators NAME`: skip functions with this decorator, for example `jit.script`. Can be repeated.
- `--[no-]ignore-overloads`: skip functions decorated with `@overload`. (default: `False`)
- `--[no-]ignore-private`: skip private functions, like `_method`. (default: `True`)
- `--[no-]fix`: automatically fix violations of rule 3. (default: `False`)
- `--[no-]debug`: print debug information. (default: `False`)

## Example

```toml
{ id = "check-signatures", args = ["--max-positional-args=4", "--exclude-names=forward"] }
```
