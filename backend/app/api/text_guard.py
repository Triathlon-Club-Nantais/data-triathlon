"""Refus, en 422, des valeurs que la base ou la réponse ne savent pas écrire.

PostgreSQL refuse le caractère NUL ; un surrogate isolé ne s'encode pas en UTF-8 ;
`NaN` et l'infini (dont `1e400`, lu comme `inf`) ne s'écrivent pas en JSON.
Montée sur toute l'API, la garde relit ce que FastAPI a déjà lu : le corps n'est ni
relu ni réanalysé, et les routes qui le lisent elles-mêmes (flux) gardent leur borne.
"""
import math
import re

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from starlette.datastructures import UploadFile

_FORBIDDEN = re.compile(r"[\x00\ud800-\udfff]")


def _refusal(loc: tuple, message: str = "Caractère non autorisé.") -> RequestValidationError:
    # Ni la valeur ni la clé fautive telles quelles : la réponse ne s'encoderait pas.
    loc = [part if isinstance(part, int) else _FORBIDDEN.sub("?", part) for part in loc]
    return RequestValidationError(
        [{"type": "value_error", "loc": loc, "msg": f"Value error, {message}", "input": None}]
    )


def _children(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key, key
            yield key, item
    else:
        yield from enumerate(value)


def _check(loc: tuple, value) -> None:
    # Pile d'itérateurs et chemin unique : un JSON profond ou large, envoyé par un anonyme,
    # ne doit épuiser ni la récursion ni la mémoire.
    path = list(loc[:-1])
    stack = [iter([(loc[-1], value)])]
    while stack:
        for key, item in stack[-1]:
            if isinstance(item, str):
                if _FORBIDDEN.search(item):
                    raise _refusal((*path, key))
            elif isinstance(item, float) and not math.isfinite(item):
                raise _refusal((*path, key), "Nombre non autorisé.")
            elif isinstance(item, (dict, list)):
                path.append(key)
                stack.append(_children(item))
                break
        else:
            stack.pop()
            if path:
                path.pop()


async def reject_invalid_text(request: Request) -> None:
    for name, value in request.path_params.items():
        _check(("path", name), value)
    for name, value in request.query_params.multi_items():
        _check(("query", name), name)
        _check(("query", name), value)

    # Caches de Starlette : posés seulement si FastAPI a lu le corps avant nous.
    if hasattr(request, "_json"):
        _check(("body",), request._json)
    elif getattr(request, "_form", None) is not None:
        for name, value in request._form.multi_items():
            _check(("body", name), value.filename or "" if isinstance(value, UploadFile) else value)
    elif hasattr(request, "_body"):
        # Sans type JSON, FastAPI recopie les octets dans sa 422, qui doit les décoder.
        try:
            request._body.decode()
        except UnicodeDecodeError:
            raise _refusal(("body",)) from None
