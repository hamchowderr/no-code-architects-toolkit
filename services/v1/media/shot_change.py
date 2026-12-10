"""How much a picture changes from one frame to the next, for finding camera cuts.

Colour is compared by hue and saturation, which stays steady when the light flickers. A
black and white picture has no hue or saturation to compare, so every shot looks alike by
colour alone and its cuts went unseen; brightness is compared too, and the larger of the
two changes counts. On colour footage the hue and saturation change at a cut is the larger
one, so colour cuts are found as before.
"""

HUE_BINS, SATURATION_BINS, BRIGHTNESS_BINS = 16, 8, 32


def signature(hsv, cv2):
    """A frame's colour and brightness histograms, from its HSV picture."""
    colour = cv2.calcHist([hsv], [0, 1], None, [HUE_BINS, SATURATION_BINS], [0, 180, 0, 256])
    cv2.normalize(colour, colour)
    brightness = cv2.calcHist([hsv], [2], None, [BRIGHTNESS_BINS], [0, 256])
    cv2.normalize(brightness, brightness)
    return colour, brightness


def change(before, after, cv2):
    """How different two frames' signatures are: 0 the same, 1 nothing alike."""
    return max(
        cv2.compareHist(before[0], after[0], cv2.HISTCMP_BHATTACHARYYA),
        cv2.compareHist(before[1], after[1], cv2.HISTCMP_BHATTACHARYYA),
    )
