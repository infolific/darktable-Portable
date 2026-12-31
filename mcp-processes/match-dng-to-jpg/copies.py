"""The copies of a photo that Match works on, in a temporary folder: a small one for quick renders, and later both sizes
again with masks. The photo itself is only read."""
import os
import shutil

import areas
import darktable
import small_dng


class Copies:
    """photo is the DNG itself, open in the servers in large; quick is a small copy, open in those in small, or the DNG when
    it can't be copied small. writer() starts a server that writes sidecars, and log(text) notes what couldn't be done."""

    def __init__(self, large, small, dng, folder, allowed, writer, log):
        self.dng, self.folder, self.allowed, self.writer, self.log = dng, folder, allowed, writer, log
        os.makedirs(folder, exist_ok=True)
        self.photo = self.quick = darktable.Photo(large, dng, allowed)
        self.small, self.times = os.path.join(folder, "small.dng"), 1
        try:
            self.times = small_dng.make(dng, self.small)
            self.quick = darktable.Photo(small, self.small, allowed)
        except (small_dng.NotSupported, darktable.DarktableError, OSError) as e:
            self.times = 1
            log(f"{dng}: fitted on the DNG itself, which is slower: {e}")

    def sensor(self):
        """The raw image that masks refer to. NotSupported when its size can't be read."""
        raw, cut = small_dng.Dng(self.dng), self.photo.fields.get("rawprepare", {})
        return areas.Sensor(raw.width, raw.height, raw.orientation, *(int(cut.get(k, 0)) for k in ("left", "top", "right", "bottom")))

    def with_masks(self, stack, layers):
        """(photo, quick) with the edit in stack and layers of masked exposures as what further stacks go on top of."""
        whole = os.path.join(self.folder, "masked.dng")
        shutil.copyfile(self.dng, whole)
        photo = self._masked(whole, stack, layers, self.photo)
        if self.times == 1:
            return photo, photo
        # a mask's feathering is in pixels
        layers = [(name, ev, ellipses, feather / self.times) for name, ev, ellipses, feather in layers]
        small = shutil.copyfile(self.small, os.path.join(self.folder, "small-masked.dng"))
        return photo, self._masked(small, stack, layers, self.quick)

    def _masked(self, path, stack, layers, like):
        darktable.write_edit(self.writer(), path, stack, self.allowed, layers)
        return darktable.Photo(like.servers, path, self.allowed, like)

    def close(self):
        """Delete the copies."""
        shutil.rmtree(self.folder, ignore_errors=True)
