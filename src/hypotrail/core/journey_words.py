"""Classify a typed journey reply using the pinned legacy restatement rule."""

from collections.abc import Mapping
import re
import unicodedata


# Legacy commands.py and confirm.py at 4ef4925af0568dbf57ec02ed872a1af2b1f00b14.
_ACKNOWLEDGEMENT_WORDS = frozenset("""
    ok okay okey k kk yes y yep yeah yup ya sure fine go ahead do it agreed agree approve
    approved confirm confirmed correct right exactly perfect good great sounds sound looks lgtm
    keep that this one it is s let lets please thanks thank you so alright all done nice cool
    oui ouais d accord daccord garde ça ca vas parfait c est cest bon très tres bien super
    merci valide validé go entendu compris understood noted allons allez
""".split())
_FILLER_WORDS = frozenset("""
    i me my mine we us our ours you your yours he she they them their to with by for of from
    the a an and or but as then now also on in at be been being am are was were will would
    can could should shall may might must just really very quite too well oh ah hmm uh um
    use using want wanted think mean meant like same way thing what which who
    there here have has had get got take taken pick picked choose chosen those these
    je j moi m nous tu te t toi vous il ils elle elles on le la les l un une des de du et ou
    mais pour avec à au aux en sur par ce cet cette ces se y donc alors cela comme
""".split())
_IDENTIFIER = re.compile(r'\b(?:[a-z]+_(?=[0-9a-z]*\d)[0-9a-z]+|r-[0-9a-z]+'
                        r'|(?=[0-9a-f]*[a-f])(?=[0-9a-f]*\d)[0-9a-f]{8,})\b', re.IGNORECASE)
_NUMBER = re.compile(r'(?<![\d.])\d+(?:[.,]\d+)?')
_NUMBER_WORDS = {w: n for n, names in enumerate((
    'zero', 'one un une', 'two deux', 'three trois', 'four quatre', 'five cinq', 'six',
    'seven sept', 'eight huit', 'nine neuf', 'ten dix', 'eleven onze', 'twelve douze',
    'thirteen treize', 'fourteen quatorze', 'fifteen quinze', 'sixteen seize', 'seventeen',
    'eighteen', 'nineteen')) for w in names.split()}
_NUMBER_WORDS.update({w: n for n, names in (
    (20, 'twenty vingt'), (30, 'thirty trente'), (40, 'forty quarante'), (50, 'fifty cinquante'),
    (60, 'sixty soixante'), (70, 'seventy septante'), (80, 'eighty'), (90, 'ninety nonante'),
    (100, 'hundred cent'), (1000, 'thousand mille')) for w in names.split()})
_ENDORSEMENT_TOKENS = frozenset("""
    confirm confirms confirmed confirme confirmes confirmons confirmez agree agreed agrees
    approve approved approuve approuvons validate validated valide valides validons accept
    accepted accepte acceptons adopt adopte adoptons endorse endorsed suis sommes cela ceci
    ca tout fait bien clairement totalement absolument completely fully absolutely
    definitely totally entierement vraiment really hereby yes oui ok okay agreement accord
""".split())
_GENERIC_REFERENCE_WORDS = frozenset("""
    choix choice choices decision decisions proposition propositions proposal proposals
    option options chose choses thing things cela ceci ca it this that these those ce cet
    cette ces celui celle ceux celles idee idea plan approche approach solution solutions
    recommandation recommendation recommendations suggestion suggestions
""".split())

_WORD = re.compile(r"[^\W_]+")
_STEM = 5
_GENERIC = _ENDORSEMENT_TOKENS | _GENERIC_REFERENCE_WORDS


def _fold(text: str) -> str:
    text = text.lower().replace("’", "'").replace("`", "'")
    return "".join(char for char in unicodedata.normalize("NFKD", text) if not unicodedata.combining(char))


_FILLER = frozenset(_fold(word) for word in _FILLER_WORDS | _ACKNOWLEDGEMENT_WORDS)


def _words(text: str) -> list[str]:
    return _WORD.findall(_fold(_IDENTIFIER.sub(" ", text)))


def _content(tokens) -> set[str]:
    return {word for word in tokens if word not in _FILLER and not word.isdigit()}


def _numbers(text: str) -> set[float]:
    return {float(match.replace(",", ".")) for match in _NUMBER.findall(_IDENTIFIER.sub(" ", text))}


def _leaves(value):
    if isinstance(value, Mapping):
        for key, child in value.items():
            yield from _leaves(key)
            yield from _leaves(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from _leaves(child)
    elif isinstance(value, str) or type(value) in (float, int):
        yield value


def restates(words: str, restatement: str, value) -> bool:
    """Recognize repeated content words or numbers in the restatement or typed value."""
    spoken = _WORD.sub(lambda match: " " if _fold(match[0]) in _GENERIC else match[0], words)
    leaves = tuple(_leaves(value))
    texts = (restatement, *(leaf for leaf in leaves if isinstance(leaf, str)))
    mine = _content(_words(spoken))
    theirs = _content(word for text in texts for word in _words(text))
    if mine & theirs or {word[:_STEM] for word in mine if len(word) >= _STEM} & {
        word[:_STEM] for word in theirs if len(word) >= _STEM
    }:
        return True

    expected = set().union(*(_numbers(text) for text in texts))
    for amount in (leaf for leaf in leaves if not isinstance(leaf, str)):
        expected.add(float(amount))
        if 0 < amount < 1:
            expected.update((100 * amount, 100 * (1 - amount)))
    said = _numbers(spoken) | {_NUMBER_WORDS[word] for word in _words(spoken) if word in _NUMBER_WORDS}
    return bool({round(value, 6) for value in expected} & {round(value, 6) for value in said})
