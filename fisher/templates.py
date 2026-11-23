# SPDX-License-Identifier: GPL-3.0-only
"""识别模板尺寸与位置，供识别和发布流程共用。"""
W, H = 336, 598
TEMPLATE_DEFINITIONS = {
    "idle": ((134, 461, 198, 521), 7),
    "wait": ((133, 459, 200, 524), 7),
    "bite": ((114, 363, 228, 382), 9),
    "purple": ((133, 459, 201, 524), 7),
    "cap": ((248, 389, 263, 416), 6),
    "cap_left": ((80, 389, 101, 416), 6),
    "weight": ((104, 365, 122, 388), 12),
    "claim_title": ((88, 68, 248, 110), 9),
    "claim_button": ((130, 515, 166, 539), 9),
    "claim_title_traditional": ((88, 68, 248, 110), 9),
    "claim_button_traditional": ((130, 515, 166, 539), 9),
}
