"""Validações de entrada compartilhadas."""

import re


def valid_cpf(value: str) -> bool:
    """CPF com dígitos verificadores corretos (aceita pontuação)."""
    digits = re.sub(r"\D", "", value or "")
    if len(digits) != 11 or digits == digits[0] * 11:
        return False
    for size in (9, 10):
        total = sum(int(digits[i]) * (size + 1 - i) for i in range(size))
        check = (total * 10) % 11 % 10
        if check != int(digits[size]):
            return False
    return True
