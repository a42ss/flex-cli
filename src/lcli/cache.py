import datetime
import errno
import hashlib
import os
import shelve  # nosec B403 # The user-local cache stores safe-loaded configuration data.

from lcli.exceptions import LcliException


class CacheNotFoundException(LcliException):
    pass


class Cache:
    lifetime: int
    cache_key: str

    class Constants:
        EXPIRE_ON = "expire_on"
        LIFETIME = "lifetime"
        DATA = "data"

    def __init__(self, cache_directory: str, cache_keys: list, lifetime: int = 0):
        """

        :type cache_keys: list
        :type cache_directory: str
        """
        self.lifetime = lifetime
        self.cache_key = self.generate_cache_key(cache_keys)
        try:
            os.makedirs(cache_directory)
        except OSError as e:
            if e.errno != errno.EEXIST:
                raise
        self.cache_path = os.path.join(cache_directory, self.cache_key)

    def save(self, data):
        with shelve.open(  # noqa: S301 -- Cache values come from safe-loaded config.  # nosec B301 # User-local cache data is generated from safe-loaded configuration.
            self.cache_path
        ) as cache:
            cache[self.cache_key] = {
                self.Constants.DATA: data,
                self.Constants.LIFETIME: self.lifetime,
                self.Constants.EXPIRE_ON: datetime.datetime.now()
                + datetime.timedelta(self.lifetime),
            }

    @classmethod
    def generate_cache_key(cls, cache_keys: list) -> str:
        md5 = hashlib.md5(usedforsecurity=False)

        if len(cache_keys) == 1:
            md5.update(cache_keys[0].encode("utf-8"))
        else:
            md5.update("".join(cache_keys).encode("utf-8"))
        return md5.hexdigest()

    def get(self):
        result = None
        with shelve.open(  # noqa: S301 -- Cache values come from safe-loaded config.  # nosec B301 # User-local cache data is generated from safe-loaded configuration.
            self.cache_path
        ) as cache:
            if self.cache_key in cache:
                cache_data = cache[self.cache_key]

                if (
                    cache_data[self.Constants.LIFETIME] == 0
                    or cache_data[self.Constants.EXPIRE_ON] > datetime.datetime.now()
                ):
                    result = cache_data[self.Constants.DATA]
                else:
                    del cache[self.cache_key]

        if result is not None:
            return result

        raise CacheNotFoundException("Cache not found")
