"""Compare shell command lines by the words that /bin/sh splits them into.

Golden cases expect command lines that an implementation passes to /bin/sh. The blanks
between their words, and before and after them, don't change what the shell runs, so
the cases don't pin them. Quotes and escapes do change it, so they stay part of the
words.
"""

from collections.abc import Iterator

BLANKS = " \t"
QUOTES = "'\""


def shell_words(command: str) -> list[str]:
    r"""Split ``command`` into words where /bin/sh does: at blanks outside quotes.

    Each word keeps its text as written, with its quotes and backslashes, so
    ``'$5'`` and ``$5`` are different words, and ``'a b'`` is one word where
    ``a b`` is two. Quoted text inside a word keeps its blanks
    (``--notes="a  b"``), and a closing quote doesn't end a word (``'a'b``). A
    newline outside quotes separates commands, so it is a word of its own, ``"\n"``;
    consecutive ones count once, and leading and trailing ones not at all.
    Operators aren't split off: ``a&&b`` and ``a && b`` differ.

    shlex in non-POSIX mode doesn't do this: it ends a word at a closing quote, and
    splits quoted text that starts inside a word at its blanks.

    Raises ValueError for a quote that isn't closed and for a backslash at the end.
    """
    words: list[str] = []
    word = ""
    quote = ""
    characters = iter(command)
    for character in characters:
        if quote:
            word += character
            if character == quote:
                quote = ""
            elif character == "\\" and quote == '"':
                # \" and \\ don't end double-quoted text.
                word += _escaped(characters, command)
        elif character in BLANKS or character == "\n":
            if word:
                words.append(word)
                word = ""
            if character == "\n" and words and words[-1] != "\n":
                words.append("\n")
        else:
            word += character
            if character in QUOTES:
                quote = character
            elif character == "\\":
                word += _escaped(characters, command)
    if quote:
        raise ValueError(f"The quote {quote} isn't closed in {command!r}.")
    if word:
        words.append(word)
    if words and words[-1] == "\n":
        words.pop()
    return words


def _escaped(characters: Iterator[str], command: str) -> str:
    """The character after a backslash."""
    for character in characters:
        return character
    raise ValueError(f"{command!r} ends with a backslash.")
