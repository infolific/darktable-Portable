"""Adds drawn masks to a sidecar that darktable wrote. darktable-mcp has no tool for masks, but darktable reads them from
the sidecar like its own: extra exposure instances, each limited to soft ellipses, that can be edited in the darkroom."""
import base64
import re
import struct
import zlib

GROUP, ELLIPSE = 4, 32              # darktable's mask types
USE, SHOW, SUM = 1, 2, 128          # how a shape takes part in its group
EXPOSURE_VERSION, BLEND_VERSION, MASK_VERSION, ORDER_VERSION = 7, 15, 6, 4   # darktable 5.8's; later versions convert them
# darktable's default blending settings, as it writes them to a sidecar
BLENDING = zlib.decompress(base64.b64decode("eJxjYGBgYAFiCQYYOOHEgAZY0QWAgBGLGANDgz0Ej1Q+dlAx68oBEMbFxwX+AwGIBgCbGCeh"))
# the pipeline of ORDER_VERSION: a sidecar with a second instance of a module must say where that instance goes
ORDER = """rawprepare invert temperature rasterfile highlights cacorrect hotpixels rawdenoise demosaic demosaicscale
denoiseprofile bilateral rotatepixels scalepixels lens cacorrectrgb hazeremoval ashift flip enlargecanvas overlay clipping
liquify spots retouch exposure mask_manager tonemap toneequal crop graduatednd profile_gamma equalizer colorin channelmixerrgb
contrastntexture diffuse censorize negadoctor blurs primaries nlmeans colorchecker defringe atrous lowpass highpass sharpen
colortransfer colormapping channelmixer basicadj colorharmonizer colorbalance colorequal colorbalancergb satcurvergb rgbcurve
rgblevels basecurve filmic sigmoid agx filmicrgb spektrafilm lut3d colisa tonecurve levels shadhi zonesystem globaltonemap
relight bilat colorcorrection colorcontrast velvia vibrance colorzones bloom colorize lowlight monochrome grain soften
splittoning vignette colorreconstruct finalscale colorout clahe overexposed rawoverexposed dither borders watermark
gamma""".split()


def _packed(data):
    """Bytes as darktable writes them in a sidecar."""
    if len(data) <= 100:
        return data.hex()
    small = zlib.compress(data)
    return "gz%02d" % min(len(data) // len(small) + 1, 99) + base64.b64encode(small).decode()


def _mask(step, number, kind, name, points, count):
    return (f'<rdf:li darktable:mask_num="{step}" darktable:mask_id="{number}" darktable:mask_type="{kind}" '
            f'darktable:mask_name="{name}" darktable:mask_version="{MASK_VERSION}" darktable:mask_points="{_packed(points)}" '
            f'darktable:mask_nb="{count}" darktable:mask_src="{"0" * 24}"/>\n')


def _exposure(step, name, ev, instance, group, feather):
    blending = bytearray(BLENDING)
    struct.pack_into("<I", blending, 0, 3)          # on, with a drawn mask
    struct.pack_into("<i", blending, 24, group)
    struct.pack_into("<f", blending, 32, feather)
    settings = struct.pack("<iffffii", 0, 0.0, ev, 50.0, -4.0, 0, 0)
    return (f'<rdf:li darktable:num="{step}" darktable:operation="exposure" darktable:enabled="1" '
            f'darktable:modversion="{EXPOSURE_VERSION}" darktable:params="{_packed(settings)}" darktable:multi_name="{name}" '
            f'darktable:multi_name_hand_edited="1" darktable:multi_priority="{instance}" '
            f'darktable:blendop_version="{BLEND_VERSION}" darktable:blendop_params="{_packed(bytes(blending))}"/>\n')


def add_exposures(xmp, layers):
    """The sidecar xmp (text that darktable wrote, without masks) with one more exposure instance for each layer:
    (name, EV, ellipses, feathering radius in pixels). An ellipse is (center x, center y, radius x, radius y, rotation in
    degrees, soft border, opacity 0 to 1). Positions are fractions of the raw image as the sensor recorded it, sizes are
    fractions of its shorter side. ValueError when the sidecar isn't in the form this was written for."""
    end = re.search(r'darktable:history_end="(\d+)"', xmp)
    empty = re.search(r"(<darktable:masks_history>\s*)<rdf:Seq/>", xmp)
    order = f'darktable:iop_order_version="{ORDER_VERSION}"'
    if not end or not empty or xmp.count(order) != 1 or "iop_order_list" in xmp or "</darktable:history>" not in xmp:
        raise ValueError("this version of darktable writes its sidecars differently, so masks can't be added")
    first, number, steps, masks = int(end.group(1)), 1000, "", ""
    for i, (name, ev, ellipses, feather) in enumerate(layers):
        group, members = number, b""
        for k, (*shape, opacity) in enumerate(ellipses):
            number += 1
            # darktable looks up every mask under one history step, so all of them carry the first new one
            masks += _mask(first, number, ELLIPSE, f"{name} {k + 1}", struct.pack("<6fi", *shape, 0), 1)
            members += struct.pack("<iiif", number, group, USE | SHOW | (SUM if k else 0), opacity)
        masks += _mask(first, group, GROUP, f"grp {name}", members, len(ellipses))
        steps += _exposure(first + i, name, ev, i + 1, group, feather)
        number += 1
    xmp = xmp[:empty.start()] + empty.group(1) + "<rdf:Seq>\n" + masks + "</rdf:Seq>" + xmp[empty.end():]
    at = xmp.rindex("</rdf:Seq>", 0, xmp.index("</darktable:history>"))
    xmp = xmp[:at] + steps + xmp[at:]
    places = [f"{module},{n}" for module in ORDER for n in range(len(layers) + 1 if module == "exposure" else 1)]
    xmp = xmp.replace(order, order + '\n   darktable:iop_order_list="' + ",".join(places) + '"')
    return xmp.replace(end.group(0), f'darktable:history_end="{first + len(layers)}"')
