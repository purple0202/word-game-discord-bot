import aiohttp

DICT_API = "https://api.dictionaryapi.dev/api/v2/entries/en/{word}"
TIMEOUT = aiohttp.ClientTimeout(total=5)


async def is_real_word(word: str) -> tuple[bool, str]:
    """
    Returns (is_valid, reason).
    On API failure, returns (True, "API unavailable") so players are not penalised.
    """
    url = DICT_API.format(word=word.lower())
    try:
        async with aiohttp.ClientSession(timeout=TIMEOUT) as session:
            async with session.get(url) as resp:
                if resp.status == 200:
                    return True, "ok"
                elif resp.status == 404:
                    return False, "not a real word"
                else:
                    return True, "API unavailable — counted as valid"
    except Exception:
        return True, "API unavailable — counted as valid"
