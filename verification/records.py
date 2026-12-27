"""Check evidence identities and page coverage for device families."""
import re


def require(ok, message):
    if not ok:
        raise ValueError(message)


def index(records, expected, field='stock'):
    result={}
    for item in records:
        key=item[field]
        require(key not in result, 'duplicate evidence '+key)
        result[key]=item
    require(set(result)==set(expected), 'unexpected evidence coverage '+str(set(result)^set(expected)))
    return result


def page_count(leg, pages):
    states=leg['cut_states']
    require(all(re.fullmatch('[a-f0-9]{64}',k) and v for k,v in states.items()), 'invalid checkpoint')
    seq=sorted(n for group in states.values() for n in group)
    require(seq==list(range(pages+1)), 'duplicate or missing page boundary')
    return len(seq)
