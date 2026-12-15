"""Audition V3 turn worker (ported 1:1 from audition/audition_3.py)."""
from __future__ import annotations

import base64
import ctypes
import os
import random
import threading
import time
import zlib
from math import ceil
from pathlib import Path
from typing import Callable, Optional

import cv2
import numpy as np
import pydirectinput

from .audition_needs import (
    DEFAULT_MEAL_HUD_REGION,
    LOW_NEED,
    MEAL_HUD_INTERVAL_SECONDS,
    MEAL_HUD_SETTLE_SECONDS,
    MEAL_PROGRESS_POLL_SECONDS,
    MEAL_PROGRESS_REGION,
    MEAL_SLOT_GAP_SECONDS,
    MEAL_TARGET,
    MEAL_WAIT_SECONDS,
    MealHudRegion,
    MealReading,
    detect_meal_progress,
    read_food_water,
)
from .audition_room import QueenDanceRoomHelper
from .win32_utils import (
    BaseTurnWorker,
    create_mss,
    force_activate_window,
    grab_bgr,
    grab_bgra,
    hardware_key_tap,
    resolve_fivem_viewport,
    scale_rect_1080,
    user32,
)

pydirectinput.FAILSAFE = False
pydirectinput.PAUSE = 0.0

FIRST_PLAY_DELAY_SEC = 0.22
ROUND_SETTLE_SEC = 0.045
ARROW_HOLD_SEC = 0.030
ARROW_GAP_SEC = 0.028
SPACE_HOLD_SEC = 0.032
TARGET_KEY_COUNT = 12
HIGH_KEY_WIN_RATE = 0.50

_SPACE_ZLIB_B64 = (
    "eNo1k8+LHUUQx/8FQTS+N9M9013VVdU/ZuZld+NND55ED0pIxIsHPYhG0GhAPOSkIoRcFBIFz7kp"
    "OayRkIOQTYiioAiiuIuevAgiBNxk3+6+N8+e9zYFfamZT32ru75ViRuCmGl5iIIXCbHpQiK2Afwy"
    "maMzthMr9YbzMuRYZDjMnLMEHByw+AStkYEZPlXrBOKSgOMsw4KYKNWccp4hcawbH4wTBhGxnW8B"
    "umXBHIQUkksQospl6ogKc+0EG2BgktB1jmxXaTwRiweIOO8qMklxdOtjojXb5cIEJk6YdUDGJOw5"
    "od3go4gTx4m6xkzGqubgH4U6Pda4Jilr7ERKtparjnWs9JGGsCNvqK5J/dPvHnxmN/vp/cUZZz/e"
    "m56r/Oi9+eGif/7FftbPrxwR0tYxRd+4cGl3WxOUX9z/4PWDvzn8O59dVend/i4U3p3u9yoNwxAG"
    "JLRCOthWfbKYnsaqur5/4ZXDv9Rr853ZrC53/rscGojP7fXKuNUoxCsMA0rgf+93Fy/Blf3ZdHFy"
    "dGP6/s/3LsPd/g2FZE/1075/5wGyFiMGb/P4StiZbpvNg4sV4Ojw3sF8/4/it8Vbil18tj9U5FZE"
    "vr5p173fWCfD47M/XtXn/zwLcuzVHz7vTnz1zZNvb28qLvHpm9cKbZ1b3oYoQxpcGc9t/XLn2uOj"
    "D78/Uxr/6e2PCrr03ZvVy9/e2vr6qWe+3Prp1/OISzc6K3CcLZHJL21jEdXDAhP7kEmoDBxLpIKu"
    "qCwsPpJWCKIVW4AXtICGKiaxIeMJSpV9LLU+rg0ECK7VZqXhsOY6EaADilGgxYItUENOgrbZQ9kU"
    "a+hMHFcSh1emjIyy0a11mWJjdNVky8XCjhsdfKiLSI7r3HXIY6iXS5Mba54Ayz6L5F3AhDUQwrB0"
    "lMWwBYOc/+Jcl1aNIcIL/wM5SOSK"
)
_ARROW_DOWN_ZLIB_B64 = "eNpjYACB/0DAgAQGEf8/Eh9IwBgg6j8UQPn/EeR/hBQDGhdZAMk2FBegcTHdxwDnAgBJwX6C"


def _decode_raw_gray(b64_str: str, shape: tuple[int, int]) -> np.ndarray:
    raw = zlib.decompress(base64.b64decode(b64_str))
    return np.frombuffer(raw, dtype=np.uint8).reshape(shape).copy()


SPACE_TMPL = _decode_raw_gray(_SPACE_ZLIB_B64, (18, 51))
_DOWN_RAW = cv2.resize(_decode_raw_gray(_ARROW_DOWN_ZLIB_B64, (20, 16)), (20, 20), interpolation=cv2.INTER_AREA)

# ── Queen Dance Lobby / Auto-Room Templates (extracted 1:1 from 1920x1080 in-game UI) ──
_QD_OPEN_QD_TMPL = _decode_raw_gray(
    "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",
    (21, 141),
)

_QD_TAO_PHONG_TMPL = _decode_raw_gray(
    "eNqdlFtvVFUUx7+BX8AHn8RATDRtp7RQSltb2yBgJUBbkAJilYsNIKmXQCAKVoJcrCASwj1IoTDl"
    "0iLMTGfmnH1Ze++19z57n5kBhEQf4MGv4R5feSGut3Oy1y9r/df6LylfLSil3LjEJTUiGSeEvhz4"
    "iqGURF9JU6DecoFG/f8A4NJVvN/8RQ6FBMJfDiWtKGnLGUBFa291HpBUvEtjKlKiEu0YPuJVH2mu"
    "ZYmr4pbRmo8gxQpaECz3tGrZ0yTHgwYaJGqFwIV5woXSUdUJygzE1aIXlRqxQij6uDRXlmmhkFYd"
    "48I/qDzhvKASBn8+i7WWNKHPA8qCtleWNTS2ZvqvypkP3j2BmPDtjU191yJi4ultLW+3Dd673TVW"
    "YJd7jxI+0bCwffvd2qklnx77Y2bbkXx1aslr8wenXVSfjJLmb3Nn/fqSV/xBZ8OqfILrBu+RnUuz"
    "LJJkuH9mOjN+s3Wc4nTHcfJr10k62TpGsk3ztppCz6H0YONhkTsx6R4ElNOMppasHyjyhIy27Gq5"
    "kZxruKRhrnuPRsgPDXDSO5btHNPkYsfRfN/wQxFN9F2/0ty/cmpq00jUvpvDXJG+UAEF6IwxuGGQ"
    "EXF72e6r3T/pb9quu8ds9VDMfPHjD9m9lSdnmvqb3ln8xoGphWPU8Z+bz0zM+27VOrVq943erzB6"
    "aG//VZddCiGt40NrS0xNtE+I5WvJSE/WVsjAWhbm+lFLQ9P28rXeIxzOLT58pWMfq+nTmQunFvxy"
    "fMVoy+iFzst274q+IfasjtJKWUc2DpQVfLkgs6i5O/t143kt8t17pECybnBOicJkz94cv7F0POoZ"
    "zov4RNf1i5mdlzfPz4zeXDRcnM1ltvhqICmhMRalTZ/4Sm7ZiE+zSw8WO9eU6I7OaVCG7dhWRlXL"
    "dexTMNn2/d2j80+LO12Hiuebf0hm+9/8VmwMZZ3t2D/r6iiFCNGtzz8r5s60HYjLcfvGuDDy3ltr"
    "bnGe2Pu7RmKM09/fP1D0U4vGI/ZbQ2v3j0Qc6zyn6eEFq5Xb3/5614ZLz1lAoQamXU15BF0wfi4X"
    "yLZcNtQ+rBKdMk24Qm+hqqA0Z5xKKT71wRRFeHEftKqBU0UJtlafYBALOTUMnH18/+Tysy6p+qRs"
    "jYsFYMkBU1QQxLiCkdWyKkgS2wRFSrP/PLI2EZVqHp/MQn2vwgg5UGU904obqhMAq0y4BdJhObiG"
    "Sxa2xTjULjhDyAqgV9oITeouN8E3WmCE/3kwiMtpzDVYajkqjuhkokBzITAh2iTKGDAhwQqfIBpt"
    "URsluQ13J5jXazRo6lVJDBamPLy1gRzXqxH1D6O0DicORfA4WlMncA8C0zigtdIJCdnCSA8ouTR1"
    "2ZUB5MCIDvsljRSBDaHJ8FdIFKGwkKZDr2HQBqw0EDrFoC8oHV5yKxIINYp6g/8CFG/doA==",
    (19, 75),
)

_QD_TIM_PHONG_TMPL = _decode_raw_gray(
    "eNp1lOtPFFcUwP+XfmnTasAq4C4L2d0Ka3hsawEFBQSkFCXRGkwfaau11rTG2qbWreBiKYKiUgLl"
    "ubA7O3dm7uvce+exy0Jp0/Rv6WCyKzHd37czJ/nNuefecwB8HIPmODjcBimEIaAMzMNcKewUY76P"
    "vdi2XGFJRmyMgFk2sDKAwByQg0vxq/9RlvJMy9TF3+tKchBl4AocmmelvNzHnocKmwgbuziNLcaZ"
    "4GVwc74J4H/zex5JpEBq9YMza5CjmqNbZfjzfuQJQxgXY7qPFwcTilFJ0idvOlnFadl68k6ikcqX"
    "+Vf7IzUMnkFtbdm1OXVNRXWTKwn/MgJZXbkpK+2XjLin0gs6ArpjAoECoxaSnEsui55v6g5GKkOX"
    "7tUnU+01sScGfBmuJwxZ94KvH66+u3Xx/cUcHYqvCqs/FGn4hdBTFdc88lnnjLA+P/RGdT8qeihN"
    "RqZNePzmtDgVOvDgL+gIxjFiVqJuzLvYrg23bAg+egyTE30pNNw6s91d0bOUv17/CPVFf92a/6rk"
    "UYVkNIH1qcBt7Vw8/ElmNlrXTgQlD6om1q7XL59vzOiZwfgfE8HvFF95d2TtZKxqxLwZWrkT/tnv"
    "gEiX3g+dqJjGLHl0Sus6NxLWvu3ri1qGaY9XjTuDzbOjbx2pDNTG0JXjDwFnPjy93nFivCJxK7ww"
    "FH3qMb66VWo0flSVJHYy8JvZO/Bj5e3+a5cbLGrbs68drGl9tjvUOCuMzndSo8ElB1BPx1Jvz/xA"
    "8/ng4nBTej50oPnpS89E9QRnD2tm0HvdC/GmlpVLTVkDe4lgwskC/ahplbLR2Mad2jHHnTl2a3mw"
    "LzMXi779/GpsHLufNvxe1BCYPDTJrMnApNk1sPFFqI33HkeGA2PV9x2w4XI8q9CViDYXHmHujYbF"
    "TGcvcb8ONM6gxpM6vXr0WdGTVT+1TjHtcWB6bfDs8lL3D+jjbpNzcjfwvaZy2RunFy1xtgunUwOH"
    "W9o2wei/kAKtq23un80ztUciDSWPl9aZqQpEx9jAUlJCzG3MMMd80yVEbkB+Y8smrvDyGJsFLUdF"
    "AbazKcmFC0gYpOjRPWljkmEO98eEUMlVQaPEEO4mN3eEuWt5tmDCwgS7OdtVUuVM6s+Zm8N+AtPS"
    "e2Zc2RYXWIG97RHi6pzu6jmGXcWzz7cMwIRLQiGT9TxE17N5EzSOdOYpWwml2E5pvri/TCjzqxHc"
    "34iMCUykToX/XSnCFRGgbJNJwP7qoi7ZuxkKEpTrKEOwF+f6D+a3rW0=",
    (19, 72),
)

_QD_BAT_DAU_TMPL = _decode_raw_gray(
    "eNpdlNtvE0cUh/+a0ofWUqCG2thxEkwS4ypBSYHeoVKDlAYpvUGgEZESoV4QEuoDtA9V1Uq0hSIk"
    "1FxIHO96d+c+c2b2ajtF4o/pGmWN5e9p97f6Zs4c7RyAV/igpfCFUUMEoONQxUwPwFPYIZQxCVxQ"
    "MUQaMyyYLwcIB0igC1EA3XCIOEnCbhLDYNarwxyCmsYIotkwB9Sj3q4QfIBeHZkX6Fi7ocLDnu5g"
    "tdP26aDX288/pNugD979iyZmiM3K2h8nVpr2YNY7Y/ZM3Wp5/HEwrJmOd3ryu6mHnj9Az1NMMWQH"
    "Hjb7xkJEIQwsZoI71EiCSEe31S7d51i2kZFtHmU9xVeP5Efff0giPjN603WXipWjuepdRun1/HRx"
    "7OfnQN2vcgsM7MWPQNszNzJPX3qPPCmt2eZxrlrHUraWZ3a4AQyL1Rb98di1TvSo+EZh08GfzGu0"
    "O76eecnc7N6jkVUZrVdWT9yjyl0ube1izV58cZLK5uXatr12/If8fdG8MKn2/q5/k3ntc0cK+SXt"
    "NU5f3DzzdZzI62VPCiD3yq/Xv/eujjvogzqduuD5Vwq23hldybznc7OtVu1j9lvlTjhWa3XZjZIr"
    "HCbNxptbQi2V957lF6F21nXmz9ro35ML/b58OOfEU+f2L1dLbxeqTw/oahkpoVh0c/LZf63zZ8Td"
    "U7l8/q3b9qXpp+SX/J2+d7Hi2aVPw3c+S4LfJ64J8W3RwxyYvVzY89eP3YLPZy395/EF+dPIP/jW"
    "SDPzGitHKyNz+P6pDRdYbYbQjaKl0tz5sjDxWv3Jwa/T5/WLrStjlro9kZt/EPT7ybhgPKJ2aLZD"
    "IaOubqaBz6hqEIw59Vo02rZkbCJMkIUambdPOAoAGRdi4JSzsN0WoJh2fa048ty4Y4RDECVMh9gz"
    "/TuosIiJI7cS6VLmOdICj3LJFVgsXUdTCwKtJQOh22AhA/3/RRsugPlccZ5+V0RxaqhP0vWwFFIo"
    "o5kQSoUK0leu+ucTUUQ0CIZoOickaJdxX4Ckwufp3DACpaMlvacorcJI+rLQ/wFgIzeV",
    (21, 56),
)

_QD_BAI_HAT_TMPL = _decode_raw_gray(
    "eNp10LtOwzAUgOGXQqJN7dix42uadGJhQDwAMwNDy9AHQDBwkRAXlQmJLkWVClRFpW3iNL0MsPIq"
    "OJUoUlT+4Xj6dHSspFqltWSMM0E5YYr7NmojNu8vjAmGEEA77JOnVlwLGUgqatqnNZ8ptoFjGwLY"
    "pVvAqRR4IESgRLT7vmwSP4R6I0cIufrZtFzqFHhVScEo12E7O5U8oP9wV/SWRxRUQIFLe7oQjPgB"
    "0VRQUeT5zLdDx3UJxN6aS/1oPvtZfGO/juvOPBns+YoeTMxJ7n3udycdD198pA3MEWokcVp34fk0"
    "m86y8dsO4LRjjJkvF/WA8Wg4zrJDztUvxznvlcD9LG4iVKZPo2xxS9CZmX4lZvRaAzJ8iAf718n4"
    "OAqjRjzop5fc0+vtjPaSlyq5m6X1skfUMO0m7RJ29NX3ouXBbfADmA+41Q==",
    (8, 63),
)

_QD_ANES_CHOSEN_TMPL = _decode_raw_gray(
    "eNq1lNtrFFcYwP+ngjRh98y5z+xmdxNFjKY2Wmj/CR9E0+3Fgg+x2CQmRArtUxFUvLRiBQ2iYmmT"
    "3Wij9mIurea249zOdSfi7LJLQqD1yd/LfN85M7/h+zjnYxjQ9zxfNT52QR8D+TxwIIQItnAy2gHC"
    "lHjOXf0L6kAgdjDInjmCKsvJWHcdAEwxol/LKL2AOMnyTIcQbO3BDq34ZTLJ4Kyodb/DELV9gKN8"
    "IYrHt32EI8j/FU/1U8i5SzjLEwf3OgRwknN52RnwMM/1BeYcB7Oq7ub6KO1xOaTAYShXIAjnehjm"
    "xIPceR/mAKCAspHQjNp4CJWOb8TTDbtWpqgkVLh2AJVXkkRcPhXKQP1Rmde/3rfJhIvYjJbqci/6"
    "PlDx5v7BdX+CTEuZmB9a9TKKbwbP+//SVxD+TGmZGv8ar4ZhbO1iYcGkr9SlU35i1QpdUJH05cYw"
    "rQdyy+jJEV+Gan24GKQTpetKhcJ+CwBktPwi/qlyO1gegMfj5GxhOaqzW8ESr4T+0TmzMcgdvDcO"
    "pjy3Lpfcc6l/qBjEZ+hNf+50KK9yRvs3o/ES2keKK+I6AAy7n1prjdbqA7cq5CduzT6jv0faREoP"
    "f9VoCjXp7U30tMPq6axX1fajL2JhTWDvleeTSNWLWXPPkgehXpfNq5mP9M4kOhTa+D/yY7EdxDWz"
    "6D0R/7iM0T0DqPhIrQ5WwsZ5z30cPcw64h89GTRHKSsUQV/5u0hdKG6+nOyP1ob2bcRXsnphZSme"
    "L/fg39RirirVYfIofIarq0LprKP3tdlSC7Sw2mw+oY/lHP8ySofIn2LL6hcHP1+TRjS/KSVmquK/"
    "TmIrfwaA8/FGOgFKZEyGUydFdITNqiWIRqNYi4u0Fsl480OC7gTyb1SXNTqixAHsLmhlgoMnhNbm"
    "Biw3xJg3I9Nbq+oGANvntnt2d8b/BdzFjvuxy7edZ+E78+EOb/dle9mldzq0320NAcf533qdXezw"
    "QSebAV1ak6Wdt+fC9v/zHbr5bl93HYA3pxsvnw==",
    (15, 80),
)

_QD_ANES_ITEM_BIN_TMPL = _decode_raw_gray(
    "eNrtUCFLQ1EYPTxExCRmg8FgsA2DiIylhWES08KC5THGGAtDHiIviJhlCGIeMkTEtB8gj1dkwXDD"
    "eAwZC2MsjLGwIBzPu8+gMrQaPHC/e8+53/nu4QJ/H1dfWJ+5eU0zFx6/aXtMf6Zkc56T+yjwxwAX"
    "bKrBo7CEI9XUlsqi1l0hFoGs6u6ainNKbGivJ85ua5lZlHiC2TVYxNOgYZ/SMc9j8DI+vQzvY9El"
    "FlbReLPGFKuYtlHVRc/E08kKR9tylqzYCTJW9BltahTwanMIN1bHudg4yiRauq8UcnrWeZiIO2S+"
    "SDxPlS/5iABYZ+VMzBiw9fE9PpQ0J3FkbIsV6zXCRDB0xA7oqk5CTUMYoqb3b9vkZAUdhnHabqDQ"
    "5OMDOXDKhE+OiX/8jndW+Lf9",
    (16, 58),
)

_QD_ANES_BOX_BIN_TMPL = _decode_raw_gray(
    "eNrtUzEKwkAQPMQqiKSwEJEgEkQsJJ2lX/MJfsAiVbCykCBW4h+sRCwtgoWFRRBh3N3bxMQihXUG"
    "btm7uZ2du0uMqcE4AAgr+BSY/K5RSXlWmhexIIbY7v8KzLyAWfUpgBswtUJIrKLjcAxk6S0xNmvb"
    "ieMA1pt2lkmiCmgCx0QyDz4K2AJz4EpZTwgDj2rO+SlE0qNxKRR1jBJjlCEeNpkJXQx04wM4Zbr3"
    "TMHVwoxgkzGbUYWRiaw9VhjK3r30D9sq7+fmGgiI2FG2okfWi4A8GmA13SVnEYen/VYIfRotvRxC"
    "avKbRP0/ffEBV+ZPsQ==",
    (17, 66),
)

_QD_NHAC_RIENG_TMPL = _decode_raw_gray(
    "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",
    (16, 164),
)
_QD_SAN_SANG_TMPL = _decode_raw_gray(
    "eNqNUktPE1EU/ltNOzP3fe/cO0NbDAGV+gINiZtixJ1VcKHEjUFMMVFilIDIQ1oh6kIlaJ0p8+oU"
    "ivXxZ7zDshv9Nic53/lOvu/kAAisvIUtZYCCgU0oGERI9yyAMEK6WmgAhBCsJ6ABAaLCLRBi5zm3"
    "KDklNE8pQRBCOgjGSKaDmGLC6Fjn/jazhSSMc5bRPKt6hxgAwgRDACCDnHJVri/GZ4cFk27GcS22"
    "bVtXyuwBYO0j0xFaoNrwdPK7jjgnChsYYmIhScycEKQYrOm9zMxRZeVcru1hpZj2WaiGYd2l5aD3"
    "QPGZeJPUwhVolAhgnWBTmNZ6r1lUzk77HDrwLnI2H3dfuIACONXpJ9tS3ml3m6J0/Ufn4b3jBcn0"
    "VeI4+mSrkbDrV6TbDLzxfX8crnaCcEPpgHCufXLBdkoN/6A1XKx+C9Kl6BFnmFSD49slVphLdoLZ"
    "Eb57GK/vttSN1MNYxxYAWst/vMaZor/1+vCKcy1d86LWMuLCpjeTk3dDzl6nFj0Do2/8jfbR10t3"
    "05fv02iMmADemp1OwtHnafrraAlN9rbm+skTPsTFVJ3v/5yopqEXf5TmXn/C630e4d/jq6tJBXIA"
    "a3E/eaz81pRMvji1qGGvdBcJl3CmFx+/xa/Sp6SRTA5/iC6XD/wKn4+8KD6f5csD02CSIMQZYszJ"
    "CxcrpK/pmgbKIWVYjmAlhpmgNlaW5JQRIaFh4H9g8M2yHvwPHRkAPv3rv3u6Lko=",
    (14, 56),
)

ARROW_TEMPLATES = {
    "down": _DOWN_RAW,
    "up": cv2.rotate(_DOWN_RAW, cv2.ROTATE_180),
    "right": cv2.rotate(_DOWN_RAW, cv2.ROTATE_90_COUNTERCLOCKWISE),
    "left": cv2.rotate(_DOWN_RAW, cv2.ROTATE_90_CLOCKWISE),
}

ARROW_SYMBOLS = {"up": "↑", "down": "↓", "left": "←", "right": "→"}
OPPOSITE_DIR = {"up": "down", "down": "up", "left": "right", "right": "left"}

SCALES = [0.48, 0.53, 0.60, 0.67, 0.75, 0.85, 0.93, 1.00, 1.08, 1.17, 1.25, 1.33, 1.50, 1.67, 1.85, 2.00]
_SCALED_SPACE_TMPLS = {
    sc: cv2.resize(
        SPACE_TMPL,
        (max(12, int(round(SPACE_TMPL.shape[1] * sc))), max(5, int(round(SPACE_TMPL.shape[0] * sc)))),
        interpolation=cv2.INTER_AREA if sc <= 1.0 else cv2.INTER_LINEAR,
    )
    for sc in SCALES
}

_BALL_KERNEL_CACHE: dict[int, np.ndarray] = {}


def get_ball_kernel(r_outer: int) -> np.ndarray:
    r_outer = max(4, int(r_outer))
    if r_outer in _BALL_KERNEL_CACHE:
        return _BALL_KERNEL_CACHE[r_outer]

    sz = r_outer * 2 + 3
    yy, xx = np.ogrid[:sz, :sz]
    c = sz // 2
    dist = np.hypot(xx - c, yy - c)

    k = np.zeros((sz, sz), dtype=np.float32)
    k[dist <= r_outer * 0.33] = 2.2
    k[(dist >= r_outer * 0.44) & (dist <= r_outer * 0.78)] = -1.6
    k[(dist >= r_outer * 0.85) & (dist <= r_outer * 1.08)] = 1.2
    k -= k.mean()

    _BALL_KERNEL_CACHE[r_outer] = k
    return k


class BalancedRateDecider:
    def __init__(self, win_rate: float = 0.50, deck_size: int = 4):
        self.win_rate = max(0.0, min(1.0, win_rate))
        self.deck_size = max(2, deck_size)
        self._deck: list[bool] = []
        self.total_12 = 0
        self.wins_12 = 0

    def next_decision(self) -> bool:
        if not self._deck:
            wins = int(round(self.deck_size * self.win_rate))
            self._deck = [True] * wins + [False] * (self.deck_size - wins)
            random.shuffle(self._deck)
        decision = self._deck.pop()
        self.total_12 += 1
        if decision:
            self.wins_12 += 1
        return decision


# ── Hardware SendInput (simultaneous Virtual-Key + ScanCode + ExtendedKey for Arrow/Space) ──
_ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", _ULONG_PTR),
    ]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", _ULONG_PTR),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("union", _INPUT_UNION)]


# (wVk, wScan, is_extended)
_DANCE_KEY_MAP = {
    "up": (0x26, 0x48, True),
    "down": (0x28, 0x50, True),
    "left": (0x25, 0x4B, True),
    "right": (0x27, 0x4D, True),
    "space": (0x20, 0x39, False),
    "e": (0x45, 0x12, False),
}


def _send_mouse(flags: int, dx: int = 0, dy: int = 0, mouse_data: int = 0) -> int:
    inp = _INPUT(type=0)
    inp.union.mi = _MOUSEINPUT(dx=dx, dy=dy, mouseData=mouse_data, dwFlags=flags, time=0, dwExtraInfo=0)
    return int(user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT)))


def _move_abs_cursor(x: int, y: int) -> None:
    vx, vy = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
    vw, vh = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
    ax = int((x - vx) * 65535 / max(1, vw - 1))
    ay = int((y - vy) * 65535 / max(1, vh - 1))
    _send_mouse(0x0001 | 0x8000 | 0x4000, ax, ay)


def nui_mouse_click(x: int, y: int, hwnd: Optional[int] = None) -> None:
    """Click chuẩn NUI/CEF FiveM (dịch nhẹ chuột kích hoạt hover trước khi nhấn nhả)."""
    if hwnd and user32.GetForegroundWindow() != hwnd:
        force_activate_window(hwnd, wait_sec=0.03)
    ix, iy = int(round(x)), int(round(y))
    _move_abs_cursor(ix - 3, iy)
    time.sleep(0.035)
    _move_abs_cursor(ix, iy)
    user32.SetCursorPos(ix, iy)
    time.sleep(0.055)
    _send_mouse(0x0002)
    time.sleep(0.055)
    _send_mouse(0x0004)


def nui_wheel_scroll(x: int, y: int, notches_delta: int = -4) -> None:
    """Cuộn chuột mượt tại đúng vị trí (notches_delta < 0: lăn xuống, > 0: lăn lên) không giật chuột."""
    ix, iy = int(round(x)), int(round(y))
    pt = ctypes.wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    if abs(pt.x - ix) > 4 or abs(pt.y - iy) > 4:
        _move_abs_cursor(ix, iy)
        user32.SetCursorPos(ix, iy)
        time.sleep(0.03)
    step_val = (120 if notches_delta > 0 else -120) & 0xFFFFFFFF
    for _ in range(max(1, abs(int(notches_delta)))):
        _send_mouse(0x0800, 0, 0, step_val)
        time.sleep(0.006)


def _is_fivem_foreground(game_hwnd: Optional[int], hub_hwnd: int = 0) -> bool:
    fg = int(user32.GetForegroundWindow() or 0)
    if not fg or (hub_hwnd and fg == hub_hwnd):
        return False
    if game_hwnd:
        if fg == game_hwnd:
            return True
        pid_fg = ctypes.c_ulong(0)
        pid_gm = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(fg, ctypes.byref(pid_fg))
        user32.GetWindowThreadProcessId(game_hwnd, ctypes.byref(pid_gm))
        return bool(pid_gm.value and pid_fg.value == pid_gm.value)
    return True


_QD_SCALE_CACHE: dict[tuple[int, float], np.ndarray] = {}


def _scaled_qd_tmpl(tmpl: np.ndarray, scale: float) -> np.ndarray:
    s = round(max(0.50, min(2.20, float(scale))), 3)
    if abs(s - 1.0) <= 0.03:
        return tmpl
    key = (id(tmpl), s)
    cached = _QD_SCALE_CACHE.get(key)
    if cached is not None:
        return cached
    th, tw = tmpl.shape[:2]
    nw = max(8, int(round(tw * s)))
    nh = max(4, int(round(th * s)))
    resized = cv2.resize(tmpl, (nw, nh), interpolation=cv2.INTER_AREA if s < 1.0 else cv2.INTER_LINEAR)
    _QD_SCALE_CACHE[key] = resized
    return resized


def _match_qd_roi(
    full_gray: np.ndarray,
    tmpl: np.ndarray,
    scale: float,
    rx1: float,
    ry1: float,
    rx2: float,
    ry2: float,
    alt_scale: float = 0.0,
) -> tuple[float, int, int, int, int]:
    """Trả về (score, top_left_x, top_left_y, center_x, center_y) trong tọa độ ảnh full_gray (tự thử cả DPI 100% & 125%/150%)."""
    gh, gw = full_gray.shape[:2]
    x1 = max(0, min(gw - 8, int(round(gw * rx1))))
    y1 = max(0, min(gh - 8, int(round(gh * ry1))))
    x2 = max(x1 + 8, min(gw, int(round(gw * rx2))))
    y2 = max(y1 + 8, min(gh, int(round(gh * ry2))))
    roi = full_gray[y1:y2, x1:x2]

    candidates = [scale]
    if alt_scale > 0.4 and abs(alt_scale - scale) > 0.06:
        candidates.append(alt_scale)

    best_out = (0.0, 0, 0, 0, 0)
    for sc_try in candidates:
        st = _scaled_qd_tmpl(tmpl, sc_try)
        th, tw = st.shape[:2]
        if roi.shape[0] < th or roi.shape[1] < tw:
            continue
        res = cv2.matchTemplate(roi, st, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        if float(max_val) > best_out[0]:
            tlx = x1 + int(max_loc[0])
            tly = y1 + int(max_loc[1])
            best_out = (float(max_val), tlx, tly, tlx + tw // 2, tly + th // 2)
            if best_out[0] >= 0.88:
                break
    return best_out


def _count_ready_guests(full_gray: np.ndarray, scale: float) -> int:
    gh, gw = full_gray.shape[:2]
    x1 = max(0, int(round(gw * 0.54)))
    x2 = min(gw, int(round(gw * 0.67)))
    y1 = max(0, int(round(gh * 0.45)))
    y2 = min(gh, int(round(gh * 0.88)))
    roi = full_gray[y1:y2, x1:x2]
    st = _scaled_qd_tmpl(_QD_SAN_SANG_TMPL, scale)
    if roi.shape[0] < st.shape[0] or roi.shape[1] < st.shape[1]:
        return 0
    res = cv2.matchTemplate(roi, st, cv2.TM_CCOEFF_NORMED)
    ys, _ = np.where(res >= 0.76)
    if len(ys) == 0:
        return 0
    min_dy = max(14, int(round(32.0 * scale)))
    rows: list[int] = []
    for yy in sorted(int(v) for v in ys):
        if not rows or abs(yy - rows[-1]) >= min_dy:
            rows.append(yy)
    return len(rows)


def _norm_qd_text(gray: np.ndarray) -> np.ndarray:
    """Triệt tiêu hoàn toàn nền hover tím/xám (<=55 -> 0) và chuẩn hóa chữ sáng (>=180 -> 255) mượt ở mọi độ phân giải."""
    return np.clip((gray.astype(np.float32) - 55.0) * (255.0 / 125.0), 0.0, 255.0).astype(np.uint8)


def inspect_queen_dance_screen(
    full_gray: np.ndarray,
    gx: int,
    gy: int,
    scale: float,
    target_players: int = 1,
    since_tao_phong_sec: float = 999.0,
    mon_dpr: float = 1.0,
) -> Optional[dict]:
    """
    Phân tích màn hình sảnh Queen Dance hiện tại (Auto-Scale mọi độ phân giải) và trả về hành động tiếp theo:
      - 'start_game'           : Đã chọn Anesthesia & đủ người Sẵn Sàng -> click nút BẮT ĐẦU
      - 'wait_players'         : Đã chọn Anesthesia, đang chờ đủ người Sẵn Sàng (ready / target)
      - 'pick_anesthesia'      : Thấy đúng chữ nhị phân 'Anesthesia' trong danh sách -> click chọn
      - 'scroll_song_dropdown' : Danh sách BÀI HÁT đang mở nhưng chưa thấy Anesthesia -> giữ chuột cuộn tìm
      - 'open_song_dropdown'   : Danh sách BÀI HÁT đang đóng & chưa phải Anesthesia -> click mở 1 lần
      - 'scroll_sidebar_up'    : Cột phải bị cuộn lệch làm khuất mục BÀI HÁT -> cuộn cột phải lên đầu
      - 'create_room'          : Đang ở Danh Sách Phòng -> click nút TẠO PHÒNG
      - 'find_room'            : Đang ở tab trống 'Bạn chưa tham gia phòng' -> click TÌM PHÒNG
      - 'press_e_arcade'       : Đứng trước máy thùng [E] MỞ QUEEN DANCE -> nhấn phím E
    """
    need_p = max(1, min(5, int(target_players)))
    gh, gw = full_gray.shape[:2]
    alt_sc = round(scale * float(mon_dpr), 3) if float(mon_dpr) > 1.05 else 0.0
    if alt_sc > 0.4:
        _, _, _, _, _ = (0, 0, 0, 0, 0)
        # Tự xác định scale thực tế mà CEF FiveM đang vẽ trên màn phụ (1.0x hay 1.25x/1.50x theo DPI màn hình)
        s_base = _match_qd_roi(full_gray, _QD_BAT_DAU_TMPL, scale, 0.40, 0.14, 0.62, 0.36)[0]
        s_alt = _match_qd_roi(full_gray, _QD_BAT_DAU_TMPL, alt_sc, 0.40, 0.14, 0.62, 0.36)[0]
        if s_alt > s_base + 0.08 and s_alt >= 0.74:
            alt_sc, scale = scale, alt_sc

    # 1. Đang ở trong PHÒNG CỦA TÔI (có nút BẮT ĐẦU)
    sc_bd, _, _, bd_cx, bd_cy = _match_qd_roi(full_gray, _QD_BAT_DAU_TMPL, scale, 0.40, 0.14, 0.62, 0.36, alt_sc)
    if sc_bd >= 0.78:
        # 1a. Kiểm tra thẻ 'BÀI HÁT ĐÃ CHỌN' bên trái đã là Anesthesia chưa
        sc_anes_left, _, _, _, _ = _match_qd_roi(full_gray, _QD_ANES_CHOSEN_TMPL, scale, 0.25, 0.24, 0.53, 0.45, alt_sc)
        is_anesthesia_selected = sc_anes_left >= 0.78

        # Định vị nhãn 'BÀI HÁT' ở cột phải (dò dọc toàn bộ cột phải phòng khi cột phải bị cuộn)
        sc_bh, bh_tlx, bh_tly, _, _ = _match_qd_roi(full_gray, _QD_BAI_HAT_TMPL, scale, 0.62, 0.15, 0.88, 0.85, alt_sc)

        if not is_anesthesia_selected:
            # Nếu cột phải bị cuộn xuống thấp làm khuất hoặc đẩy BÀI HÁT xuống quá nửa dưới -> cuộn cột phải lên trên đầu
            if sc_bh < 0.72 or bh_tly > int(gh * 0.48):
                return {
                    "action": "scroll_sidebar_up",
                    "x": gx + int(round(gw * 0.75)),
                    "y": gy + int(round(gh * 0.52)),
                }

            box_x = gx + bh_tlx + int(round(118.0 * scale))
            box_y = gy + bh_tly + int(round(44.0 * scale))

            # Kiểm tra danh sách thả xuống BÀI HÁT đang ĐÓNG hay MỞ:
            # Khi ĐÓNG, dòng 'NHẠC RIÊNG CHO PHÒNG' ngay bên dưới hiện rõ (score >= 0.68).
            # Khi MỞ, bảng danh sách bài hát đè lên che khuất hoàn toàn dòng này (score < 0.68)!
            nr_x1 = max(0, bh_tlx - int(round(12 * scale)))
            nr_x2 = min(gw, bh_tlx + int(round(215 * scale)))
            nr_y1 = max(0, bh_tly + int(round(75 * scale)))
            nr_y2 = min(gh, bh_tly + int(round(145 * scale)))
            nr_roi = full_gray[nr_y1:nr_y2, nr_x1:nr_x2]
            st_nr = _scaled_qd_tmpl(_QD_NHAC_RIENG_TMPL, scale)
            sc_nr = 0.0
            if nr_roi.shape[0] >= st_nr.shape[0] and nr_roi.shape[1] >= st_nr.shape[1]:
                sc_nr = float(cv2.matchTemplate(nr_roi, st_nr, cv2.TM_CCOEFF_NORMED).max())
            dropdown_is_open = sc_nr < 0.68

            if not dropdown_is_open:
                # Kiểm tra thêm ngay trong hộp chọn đang đóng xem chữ đậm 'Anesthesia' đã được chọn sẵn chưa
                bx1 = max(0, bh_tlx + int(round(4 * scale)))
                bx2 = min(gw, bh_tlx + int(round(115 * scale)))
                by1 = max(0, bh_tly + int(round(22 * scale)))
                by2 = min(gh, bh_tly + int(round(64 * scale)))
                box_norm = _norm_qd_text(full_gray[by1:by2, bx1:bx2])
                st_box_norm = _scaled_qd_tmpl(_QD_ANES_BOX_BIN_TMPL, scale)
                if (
                    box_norm.shape[0] >= st_box_norm.shape[0]
                    and box_norm.shape[1] >= st_box_norm.shape[1]
                    and float(cv2.matchTemplate(box_norm, st_box_norm, cv2.TM_CCOEFF_NORMED).max()) >= 0.82
                ):
                    is_anesthesia_selected = True
                else:
                    return {"action": "open_song_dropdown", "x": box_x, "y": box_y}
            else:
                # Danh sách BÀI HÁT đang MỞ -> chỉ dò cột chữ đầu dòng (bỏ hẳn đuôi '— NCS' và nền hover)
                mx1 = max(0, bh_tlx + int(round(6 * scale)))
                mx2 = min(gw, bh_tlx + int(round(98 * scale)))
                my1 = max(0, bh_tly + int(round(56 * scale)))
                my2 = min(gh - 8, bh_tly + int(round(372 * scale)))
                menu_norm = _norm_qd_text(full_gray[my1:my2, mx1:mx2])
                st_item_norm = _scaled_qd_tmpl(_QD_ANES_ITEM_BIN_TMPL, scale)
                if menu_norm.shape[0] >= st_item_norm.shape[0] and menu_norm.shape[1] >= st_item_norm.shape[1]:
                    res_it = cv2.matchTemplate(menu_norm, st_item_norm, cv2.TM_CCOEFF_NORMED)
                    _, sc_it, _, loc_it = cv2.minMaxLoc(res_it)
                    if float(sc_it) >= 0.82:
                        hit_x = gx + mx1 + int(loc_it[0]) + st_item_norm.shape[1] // 2 + int(round(20 * scale))
                        hit_y = gy + my1 + int(loc_it[1]) + st_item_norm.shape[0] // 2
                        return {"action": "pick_anesthesia", "x": hit_x, "y": hit_y}

                # Chưa thấy chữ Anesthesia trong vùng hiển thị hiện tại -> giữ yên chuột giữa danh sách để cuộn tìm!
                list_mid_y = gy + min(gh - 40, bh_tly + int(round(195 * scale)))
                return {"action": "scroll_song_dropdown", "x": box_x, "y": list_mid_y}

        ready_total = 1 + _count_ready_guests(full_gray, scale)
        if ready_total >= need_p:
            return {
                "action": "start_game",
                "x": gx + bd_cx,
                "y": gy + bd_cy,
                "ready": ready_total,
                "target": need_p,
            }
        return {
            "action": "wait_players",
            "x": 0,
            "y": 0,
            "ready": ready_total,
            "target": need_p,
        }

    # 2. Đang ở DANH SÁCH PHÒNG (có nút TẠO PHÒNG)
    sc_tp, _, _, tp_cx, tp_cy = _match_qd_roi(full_gray, _QD_TAO_PHONG_TMPL, scale, 0.62, 0.48, 0.90, 0.74, alt_sc)
    if sc_tp >= 0.78:
        return {"action": "create_room", "x": gx + tp_cx, "y": gy + tp_cy}

    # 3. Đang ở màn 'BẠN CHƯA THAM GIA PHÒNG' (chờ 2.5s sau khi vừa bấm Tạo Phòng để server kịp mở phòng)
    sc_tim, _, _, tim_cx, tim_cy = _match_qd_roi(full_gray, _QD_TIM_PHONG_TMPL, scale, 0.42, 0.46, 0.66, 0.70, alt_sc)
    if sc_tim >= 0.78 and since_tao_phong_sec >= 2.5:
        return {"action": "find_room", "x": gx + tim_cx, "y": gy + tim_cy}

    # 4. Đứng ngoài máy thùng [E] MỞ QUEEN DANCE (mở rộng ry2 lên 0.75 cho màn phụ 125%/150% DPI!)
    sc_open, _, _, _, _ = _match_qd_roi(full_gray, _QD_OPEN_QD_TMPL, scale, 0.01, 0.36, 0.28, 0.75, alt_sc)
    if sc_open >= 0.75:
        return {"action": "press_e_arcade", "x": 0, "y": 0}

    return None


def _send_dance_key(key_name: str, is_up: bool = False) -> None:
    info = _DANCE_KEY_MAP.get(key_name)
    if info is None:
        if is_up:
            pydirectinput.keyUp(key_name, _pause=False)
        else:
            pydirectinput.keyDown(key_name, _pause=False)
        return
    vk, scan, ext = info
    flags = (0x0001 if ext else 0) | (0x0002 if is_up else 0)
    inp = _INPUT(type=1)
    inp.union.ki = _KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))


def release_all_dance_keys() -> None:
    for k in ("up", "down", "left", "right", "space"):
        try:
            _send_dance_key(k, is_up=True)
        except Exception:
            pass


def tap_key(key_name: str, hold: float = ARROW_HOLD_SEC, hwnd: Optional[int] = None) -> bool:
    if hwnd and not _is_fivem_foreground(hwnd):
        return False
    _send_dance_key(key_name, is_up=False)
    try:
        time.sleep(hold)
    finally:
        _send_dance_key(key_name, is_up=True)
    return True


def locate_audition_widget(gray_roi: np.ndarray, roi_left: int, roi_top: int, expected_scale: float = 1.0):
    rh, rw = gray_roi.shape[:2]
    best_score = -1.0
    best_info = None

    # Chỉ dò các tỷ lệ hợp lý quanh độ phân giải thực của FiveM (loại bỏ hoàn toàn bắt nhầm icon nhỏ 0.48x ở minimap/menu!)
    min_sc = max(0.46, expected_scale * 0.72)
    max_sc = min(2.10, expected_scale * 1.35)
    candidates = [item for item in _SCALED_SPACE_TMPLS.items() if min_sc <= item[0] <= max_sc]
    candidates = candidates or _SCALED_SPACE_TMPLS.items()
    ordered = sorted(candidates, key=lambda item: abs(item[0] - expected_scale))

    for sc, tmpl in ordered:
        th, tw = tmpl.shape[:2]
        if rh < th + 12 or rw < tw + 12:
            continue
        res = cv2.matchTemplate(gray_roi, tmpl, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        if max_val > best_score:
            best_score = float(max_val)
            best_info = (sc, max_loc[0], max_loc[1], tw, th)
            if best_score >= 0.84:
                break

    if best_info is None or best_score < 0.72:
        return None

    sc, lx, ly, tw, th = best_info
    local_target_x = int(round(lx + 25.0 * sc))
    local_track_y = int(round(ly - 13.5 * sc))
    local_space_y = int(round(ly + 9.0 * sc))

    if local_track_y < int(10 * sc) or local_target_x < 6 or local_target_x >= rw - 6:
        return None

    y1 = max(0, local_track_y - max(4, int(8 * sc)))
    y2 = min(rh, local_track_y + max(5, int(9 * sc)))
    x1 = max(0, local_target_x - max(4, int(6 * sc)))
    x2 = min(rw, local_target_x + max(5, int(7 * sc)))
    spike_patch = gray_roi[y1:y2, x1:x2]
    if spike_patch.size == 0 or spike_patch.max() < 135:
        return None

    return {
        "scale": sc,
        "target_x": roi_left + local_target_x,
        "track_y": roi_top + local_track_y,
        "space_y": roi_top + local_space_y,
        "score": best_score,
    }


def refresh_target_x(sct, widget: dict, scan_left: int, scan_right: int, game_top: int, game_bottom: int) -> bool:
    """
    Cập nhật lại tọa độ X/Y chính xác của chữ SPACE (kể cả khi thanh Audition vừa trượt hiệu ứng lên)
    và trả về True nếu thanh Audition thực sự đang hiển thị, False nếu đã biến mất / bắt nhầm.
    """
    sc = widget["scale"]
    tmpl = _SCALED_SPACE_TMPLS[sc]
    th, tw = tmpl.shape[:2]
    top = max(game_top, widget["space_y"] - max(20, int(42 * sc)))
    height = min(game_bottom - top, max(th + 24, int(84 * sc)))
    width = scan_right - scan_left
    if height < th or width < tw:
        return False
    bgra = grab_bgra(sct, {"left": scan_left, "top": top, "width": width, "height": height})
    if bgra is None:
        return False
    gray = cv2.cvtColor(bgra, cv2.COLOR_BGRA2GRAY)
    res = cv2.matchTemplate(gray, tmpl, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, max_loc = cv2.minMaxLoc(res)
    if max_val >= 0.70:
        widget["target_x"] = scan_left + int(round(max_loc[0] + 25.0 * sc))
        widget["track_y"] = top + int(round(max_loc[1] - 13.5 * sc))
        widget["space_y"] = top + int(round(max_loc[1] + 9.0 * sc))
        return True
    return False


def classify_single_arrow(binary_crop: np.ndarray):
    h, w = binary_crop.shape[:2]
    if h < 5 or w < 5:
        return None, 0.0

    resized = cv2.resize(binary_crop, (20, 20), interpolation=cv2.INTER_AREA)
    scores = {
        k: float(cv2.matchTemplate(resized, tmpl, cv2.TM_CCOEFF_NORMED)[0, 0])
        for k, tmpl in ARROW_TEMPLATES.items()
    }
    # Dự phòng giữ nguyên tỉ lệ khung hình (chống méo mũi tên ở 720p / viền khử răng cưa)
    side = max(h, w)
    if side > 0 and abs(h - w) >= 2:
        pad_canvas = np.zeros((side, side), dtype=np.uint8)
        yo, xo = (side - h) // 2, (side - w) // 2
        pad_canvas[yo : yo + h, xo : xo + w] = binary_crop
        padded_20 = cv2.resize(pad_canvas, (20, 20), interpolation=cv2.INTER_AREA)
        for k, tmpl in ARROW_TEMPLATES.items():
            sc_p = float(cv2.matchTemplate(padded_20, tmpl, cv2.TM_CCOEFF_NORMED)[0, 0])
            if sc_p > scores[k]:
                scores[k] = sc_p

    best_dir = max(scores, key=scores.get)
    best_score = scores[best_dir]
    if best_score < 0.54:
        return None, best_score

    top_mass = int((binary_crop[: h // 2, :] > 0).sum())
    bot_mass = int((binary_crop[h - h // 2 :, :] > 0).sum())
    left_mass = int((binary_crop[:, : w // 2] > 0).sum())
    right_mass = int((binary_crop[:, w - w // 2 :] > 0).sum())

    if best_dir == "down" and bot_mass < top_mass:
        return None, best_score
    if best_dir == "up" and top_mass < bot_mass:
        return None, best_score
    if best_dir == "right" and right_mass < left_mass:
        return None, best_score
    if best_dir == "left" and left_mass < right_mass:
        return None, best_score

    return best_dir, best_score


def detect_arrows_with_red_reverse(arrow_bgr: np.ndarray, scale: float = 1.0):
    if arrow_bgr is None or arrow_bgr.size == 0:
        return [], [], None

    gray = cv2.cvtColor(arrow_bgr, cv2.COLOR_BGR2GRAY)
    b = arrow_bgr[:, :, 0].astype(np.int16)
    g = arrow_bgr[:, :, 1].astype(np.int16)
    r = arrow_bgr[:, :, 2].astype(np.int16)
    cmax = np.maximum(np.maximum(r, g), b)
    cmin = np.minimum(np.minimum(r, g), b)

    # Tương phản cục bộ thích ứng: bắt nhạy mũi tên trắng trên Reshade/NVE tối mà vẫn triệt tiêu mây/tuyết sáng nền sau
    k_bg = max(15, int(round(27 * scale)) | 1)
    local_bg = cv2.GaussianBlur(gray, (k_bg, k_bg), 0).astype(np.int16)
    dyn_thr = np.maximum(148, local_bg + 38)
    bright_white = ((gray.astype(np.int16) >= dyn_thr) & ((cmax - cmin) < 78)).astype(np.uint8) * 255

    min_dim = max(5, int(round(10 * scale)))
    max_dim = max(20, int(round(36 * scale)))
    min_area = max(12, int(round(40 * (scale ** 2))))
    max_area = max(200, int(round(560 * (scale ** 2))))

    num_labels, _, stats, _ = cv2.connectedComponentsWithStats(bright_white)
    detected = []

    for i in range(1, num_labels):
        x, y, w, h, area = stats[i]
        if not (min_dim <= w <= max_dim and min_dim <= h <= max_dim):
            continue
        if not (min_area <= area <= max_area):
            continue
        aspect = w / max(1.0, float(h))
        if not (0.56 <= aspect <= 1.78):
            continue

        pad = max(3, min(w, h) // 3)
        x1, y1 = max(0, x - pad), max(0, y - pad)
        x2, y2 = min(gray.shape[1], x + w + pad), min(gray.shape[0], y + h + pad)
        patch_fg = bright_white[y1:y2, x1:x2] > 0
        bg_gray = gray[y1:y2, x1:x2][~patch_fg]
        fg_gray = gray[y1:y2, x1:x2][patch_fg]
        if bg_gray.size == 0 or fg_gray.size == 0:
            continue

        bg_med = float(np.median(bg_gray))
        fg_med = float(np.median(fg_gray))
        if bg_med > 142.0 or (fg_med - bg_med) < 62.0:
            continue
        if float((bg_gray < min(148.0, fg_med - 55.0)).mean()) < 0.62:
            continue

        raw_dir, _ = classify_single_arrow(bright_white[y : y + h, x : x + w])
        if raw_dir is None:
            continue

        bg_r = r[y1:y2, x1:x2][~patch_fg]
        bg_g = g[y1:y2, x1:x2][~patch_fg]
        bg_b = b[y1:y2, x1:x2][~patch_fg]
        r_med = float(np.median(bg_r))
        rg_med = float(np.median(bg_r - bg_g))
        rb_med = float(np.median(bg_r - bg_b))

        # Tách biệt tuyệt đối nút ĐỎ đảo chiều (R>>B, R>>G) với nút Hồng/Tím thường (B gần R)
        is_red = (r_med >= 85.0) and (rg_med >= 40.0) and (rb_med >= 35.0) and (rb_med >= rg_med * 0.55)
        final_dir = OPPOSITE_DIR[raw_dir] if is_red else raw_dir

        detected.append((x + w * 0.5, y + h * 0.5, raw_dir, final_dir, is_red))

    if not detected:
        return [], [], None

    detected.sort(key=lambda item: item[1])
    rows = []
    row_tol = max(10.0, 22.0 * scale)
    for item in detected:
        cy = item[1]
        if not rows or abs(cy - rows[-1]["mean_y"]) > row_tol:
            rows.append({"mean_y": cy, "items": [item]})
        else:
            rows[-1]["items"].append(item)
            rows[-1]["mean_y"] = sum(it[1] for it in rows[-1]["items"]) / len(rows[-1]["items"])

    press_keys = []
    details = []
    all_xs = []
    for row in rows:
        row["items"].sort(key=lambda item: item[0])
        for cx, _, raw_dir, final_dir, is_red in row["items"]:
            press_keys.append(final_dir)
            details.append((raw_dir, final_dir, is_red))
            all_xs.append(cx)

    center_x = 0.5 * (min(all_xs) + max(all_xs))
    return press_keys, details, center_x


def detect_ball_x_in_strip(strip_bgr: np.ndarray, scale: float = 1.0):
    if strip_bgr is None or strip_bgr.size == 0:
        return None, 0.0

    gray = cv2.cvtColor(strip_bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)
    r_outer = max(4, int(round(11.0 * scale)))
    kernel = get_ball_kernel(r_outer)
    kh, kw = kernel.shape[:2]
    if gray.shape[0] < kh or gray.shape[1] < kw:
        return None, 0.0

    mid_y = gray.shape[0] // 2
    y1 = max(0, mid_y - 2)
    y2 = min(gray.shape[0], mid_y + 3)

    filtered = cv2.filter2D(gray, cv2.CV_32F, kernel)
    band = filtered[y1:y2, :]
    margin = r_outer
    if band.shape[1] <= 2 * margin:
        return None, 0.0
    valid = band[:, margin:-margin]
    col_prof = valid.max(axis=0)
    max_val = float(col_prof.max())

    area_factor = (r_outer / 11.0) ** 2
    med_val = float(np.median(col_prof))
    if max_val < 9800.0 * area_factor or (max_val - med_val) < 7200.0 * area_factor:
        return None, max_val

    best_col = int(np.argmax(col_prof))
    sub_dx = 0.0
    if 0 < best_col < len(col_prof) - 1:
        v_l = float(col_prof[best_col - 1])
        v_m = float(col_prof[best_col])
        v_r = float(col_prof[best_col + 1])
        denom = v_l - 2.0 * v_m + v_r
        if abs(denom) > 1e-5:
            sub_dx = max(-0.5, min(0.5, 0.5 * (v_l - v_r) / denom))
    return float(margin + best_col + sub_dx), max_val


def format_arrow_details(details) -> str:
    parts = []
    for raw_d, final_d, is_red in details:
        if is_red:
            parts.append(f"[ĐỎ:{ARROW_SYMBOLS[raw_d]}->{ARROW_SYMBOLS[final_d]}]")
        else:
            parts.append(ARROW_SYMBOLS[final_d])
    return " ".join(parts)


def build_human_fail_arrows(seq):
    n = len(seq)
    cutoff = random.randint(max(1, n - 4), max(1, n - 2))
    human_seq = list(seq[:cutoff])
    human_seq.append(OPPOSITE_DIR[seq[min(cutoff, n - 1)]])
    return human_seq


class AuditionTurnWorker(BaseTurnWorker):
    def __init__(
        self,
        on_log: Callable[[str], None],
        on_status: Callable[[str, str, str], None],
        get_hub_hwnd: Optional[Callable[[], int]] = None,
        can_use_meal_slot: Optional[Callable[[int], bool]] = None,
        on_meal_values: Optional[Callable[[Optional[MealReading]], None]] = None,
    ):
        super().__init__(on_log, on_status)
        self.get_hub_hwnd = get_hub_hwnd
        self.can_use_meal_slot = can_use_meal_slot
        self.on_meal_values = on_meal_values
        self.space_lead_px = 3.0
        self.limit_12key_50pct = False
        self.auto_room = True
        self.auto_room_mode = "join"  # "join" (vào phòng Anesthesia có sẵn + Sẵn sàng) | "host" (tạo phòng mới)
        self.auto_room_players = 1
        self.auto_eat_drink = True
        self.meal_hud_region: MealHudRegion | None = None
        self._meal_until = 0.0
        self._next_meal_hud_at = 0.0
        self._next_meal_key_at = 0.0
        self._next_meal_progress_at = 0.0
        self._last_meal_progress_at: float | None = None
        self._meal_action_finished = False
        self._meal_slots: list[int] = []
        self._meal_refill_slots: set[int] = set()
        self._meal_verified_slots: set[int] = set()
        self.debug_request = threading.Event()
        self.route_count = 0
        self.debug_dir = Path(__file__).resolve().parent.parent / "audition"
        self.room_helper = QueenDanceRoomHelper(
            on_log=on_log,
            on_status=lambda t, c, d: on_status(
                t, c, d or f"Route: {self.route_count} | Auto Phòng: BẬT"
            ),
        )

    def reload_room_templates(self) -> None:
        self.room_helper.reload_templates()

    def request_debug_capture(self) -> None:
        self.debug_request.set()

    def _press_arrow_list(self, arrows: list[str], hwnd: Optional[int] = None) -> bool:
        hold = 0.022 if len(arrows) >= 9 else ARROW_HOLD_SEC
        gap = 0.020 if len(arrows) >= 9 else ARROW_GAP_SEC

        for idx, key_name in enumerate(arrows):
            if self.stop_event.is_set() or not tap_key(key_name, hold=hold, hwnd=hwnd):
                return False
            if idx + 1 < len(arrows) and self.stop_event.wait(gap):
                return False
        return True

    def _cleanup(self) -> None:
        release_all_dance_keys()

    def _read_meal_hud(self, frame: Optional[np.ndarray]) -> Optional[MealReading]:
        values = None
        if frame is not None:
            try:
                region = self.meal_hud_region or DEFAULT_MEAL_HUD_REGION
                values = read_food_water(frame, self.stop_event, region)
            except OSError as exc:
                self.on_log(f"[Audition] Không mở được bộ đọc chỉ số ăn/uống: {exc}")
        if self.on_meal_values is not None and not self.stop_event.is_set():
            self.on_meal_values(values)
        return values

    def _update_meal_refills(self, values: Optional[MealReading]) -> None:
        self._meal_verified_slots.clear()
        for slot, value in enumerate(values or (), start=1):
            if value is None:
                continue
            self._meal_verified_slots.add(slot)
            target = MEAL_TARGET if slot in self._meal_refill_slots else LOW_NEED
            if value < target:
                self._meal_refill_slots.add(slot)
            else:
                self._meal_refill_slots.discard(slot)

    def _can_open_queen_dance(self, frame: np.ndarray, hwnd: int) -> bool:
        if self.stop_event.is_set() or not self.auto_room:
            return False
        if not self.auto_eat_drink:
            return True
        if detect_meal_progress(frame):
            self.on_status("Đang đợi dùng vật phẩm xong…", "#fbbf24", "Tạm dừng mở Queen Dance")
            return False
        values = self._read_meal_hud(frame)
        if self.stop_event.is_set() or not self.auto_room or not _is_fivem_foreground(hwnd):
            return False
        if not self.auto_eat_drink:
            self._meal_refill_slots.clear()
            return True
        self._update_meal_refills(values)
        if not self._meal_refill_slots:
            return True
        if not self._meal_verified_slots.intersection(self._meal_refill_slots):
            self.on_status("Đang chờ đọc lại đồ ăn/nước…", "#fbbf24", f"Mốc ăn/uống: {MEAL_TARGET}")
            return False

        food, water = (str(value) if value is not None else "?" for value in values)
        now = time.monotonic()
        self._meal_until = now + MEAL_WAIT_SECONDS
        self._next_meal_hud_at = now + MEAL_HUD_INTERVAL_SECONDS
        self._next_meal_key_at = now
        self._next_meal_progress_at = now
        self._last_meal_progress_at = None
        self._meal_action_finished = False
        self._meal_slots = sorted(self._meal_refill_slots)
        self.on_log(f"[Audition] Đồ ăn {food} | Nước {water} → đọc lại HUD mỗi {MEAL_HUD_INTERVAL_SECONDS:.0f}s.")
        return False

    def _watch_meal_progress(self, now: float, capture_progress: Callable[[], Optional[np.ndarray]]) -> None:
        if now < self._next_meal_progress_at:
            return
        self._next_meal_progress_at = now + MEAL_PROGRESS_POLL_SECONDS
        image = capture_progress()
        if image is None:
            return
        if detect_meal_progress(image, cropped=True):
            self._last_meal_progress_at = now
            self._meal_action_finished = False
        elif self._last_meal_progress_at is not None and now - self._last_meal_progress_at >= MEAL_HUD_SETTLE_SECONDS:
            self._last_meal_progress_at = None
            self._meal_action_finished = True
            self._next_meal_hud_at = now

    def _tick_meal_pause(
        self,
        hwnd: int,
        now: float,
        capture_hud: Callable[[], Optional[np.ndarray]],
        capture_progress: Callable[[], Optional[np.ndarray]],
    ) -> bool:
        if not (self.auto_eat_drink and self.auto_room):
            self._meal_until = 0.0
            self._meal_slots.clear()
            self._meal_refill_slots.clear()
            self._meal_verified_slots.clear()
            return False
        if not self._meal_until:
            return False
        self._watch_meal_progress(now, capture_progress)
        watching_action = self._last_meal_progress_at is not None or self._meal_action_finished
        if now >= self._next_meal_hud_at and (now < self._meal_until or watching_action):
            self._next_meal_hud_at = now + MEAL_HUD_INTERVAL_SECONDS
            values = self._read_meal_hud(capture_hud())
            if self.stop_event.is_set() or not self.auto_eat_drink or not self.auto_room:
                return True
            self._update_meal_refills(values)
            if values is None:
                self._next_meal_key_at = max(self._next_meal_key_at, self._next_meal_hud_at)
            else:
                self._meal_slots = [slot for slot in self._meal_slots if slot in self._meal_refill_slots]
            now = time.monotonic()
            if self._meal_action_finished and values is not None:
                if not self._meal_refill_slots:
                    self._meal_action_finished = False
                    self._meal_until = 0.0
                    return False
                if self._meal_verified_slots.intersection(self._meal_refill_slots):
                    self._meal_action_finished = False
                    if not self._meal_verified_slots.intersection(self._meal_slots):
                        self._meal_slots = sorted(self._meal_refill_slots)
                    # The HUD sample predates OCR. Check the live progress bar again before the next key.
                    self._next_meal_progress_at = now
                    self._next_meal_key_at = now
                    self._meal_until = now + MEAL_WAIT_SECONDS
                    return True

        if watching_action:
            self.on_status("Đang chờ dùng vật phẩm…", "#fbbf24", f"Mở phòng khi các chỉ số đang bù đạt {MEAL_TARGET}")
            return True

        if now >= self._meal_until:
            self._meal_until = 0.0
            self._meal_slots.clear()
            return False

        slot = next((slot for slot in self._meal_slots if slot in self._meal_verified_slots), None)
        if (
            slot is not None and now >= self._next_meal_key_at
            and not self.stop_event.is_set() and _is_fivem_foreground(hwnd)
        ):
            self._meal_slots.remove(slot)
            action = "ăn" if slot == 1 else "uống"
            if self.can_use_meal_slot is not None and not self.can_use_meal_slot(slot):
                self.on_log(f"[Audition] Phím [{slot}] đang là phím nóng Hub. Bạn có thể {action} thủ công.")
            elif hardware_key_tap(0x30 + slot, 0x01 + slot, hold=0.07):
                self.on_log(f"[Audition] Đã nhấn [{slot}] để {action}.")
            else:
                self.on_log(f"[Audition] Gửi phím [{slot}] để {action} chưa thành công.")
            self._next_meal_key_at = time.monotonic() + MEAL_SLOT_GAP_SECONDS
            self._meal_until = max(self._meal_until, self._next_meal_key_at)

        next_check = min(self._next_meal_hud_at, self._meal_until)
        self.on_status("Đang chờ ăn/uống…", "#fbbf24", f"Đọc lại HUD sau {max(0, ceil(next_check - now))}s")
        return True

    def _run(self) -> None:
        self._meal_until = 0.0
        self._meal_slots.clear()
        self._meal_refill_slots.clear()
        self._meal_verified_slots.clear()
        self._last_meal_progress_at = None
        self._meal_action_finished = False
        with create_mss() as sct:
            vp0 = resolve_fivem_viewport(sct)
            hwnd = vp0["hwnd"]
            decider_12 = BalancedRateDecider(win_rate=HIGH_KEY_WIN_RATE, deck_size=4)

            if hwnd:
                self.on_log(
                    f"[Audition] Đã kết nối FiveM ({vp0['title']}) | Màn {vp0['mon_idx']} {vp0['width']}x{vp0['height']}"
                )
                force_activate_window(hwnd, wait_sec=0.02)
            else:
                self.on_log(f"[Audition] Chưa thấy FiveM -> tự quét Màn {vp0['mon_idx']} ({vp0['width']}x{vp0['height']}).")

            self.on_status("Đang dò khung Audition...", "#2ecc71", f"Route: {self.route_count} | Space sớm: {self.space_lead_px:+.1f}px")

            widget = None
            widget_viewport = None
            widget_locked_at = 0.0
            last_widget_verify = 0.0
            verify_fail_streak = 0
            ui_center_x = None
            is_first_route_of_session = True
            first_route_ball_start_x = None
            first_route_moving_since = None

            waiting_next_route = False
            arrows_done_this_route = False
            should_fail_this_route = False
            fail_space_offset_px = 0.0
            pending_seq = None
            route_ready_after = 0.0
            space_pressed_at = 0.0
            last_idle_scan = 0.0
            next_room_action_at = 0.0
            last_tao_phong_at = 0.0
            song_scroll_step = 0

            prev_ball_x = None
            prev_ball_t = 0.0
            ball_vel = 0.0

            while not self.stop_event.is_set():
                vp = resolve_fivem_viewport(sct)
                hwnd = vp["hwnd"]
                gx, gy, gw, gh = vp["left"], vp["top"], vp["width"], vp["height"]
                exp_sc = vp["ui_scale"]
                mon_dpr = float(vp.get("dpr", 1.0) or 1.0)

                if self.debug_request.is_set():
                    self.debug_request.clear()
                    dbg = grab_bgr(sct, {"left": gx, "top": gy, "width": gw, "height": gh})
                    if dbg is not None:
                        out_path = self.debug_dir / "audition_debug.png"
                        os.makedirs(self.debug_dir, exist_ok=True)
                        cv2.imwrite(str(out_path), dbg)
                        self.on_log(f"[DEBUG] Đã lưu {out_path.name} ({dbg.shape[1]}x{dbg.shape[0]})")

                viewport = (hwnd, gx, gy, gw, gh)
                if viewport != widget_viewport:
                    widget = None
                    widget_viewport = viewport
                if not hwnd or not _is_fivem_foreground(hwnd):
                    widget = None
                    self.on_status("Đang chờ FiveM ở cửa sổ hiện tại…", "#fbbf24", "")
                    self.stop_event.wait(0.10)
                    continue

                now = time.monotonic()

                # PHA 1: Dò tìm khung Audition ở vùng giữa-dưới màn hình (không quét nhầm minimap/chat ở góc!)
                if widget is None:
                    if self._tick_meal_pause(
                        hwnd, now,
                        lambda: grab_bgr(sct, vp),
                        lambda: grab_bgr(sct, scale_rect_1080(vp, *MEAL_PROGRESS_REGION)),
                    ):
                        self.stop_event.wait(0.15)
                        continue
                    if now - last_idle_scan < 0.08:
                        self.stop_event.wait(0.08 - (now - last_idle_scan))
                        continue
                    last_idle_scan = now

                    sub_reg = {
                        "left": gx + int(gw * 0.22),
                        "top": gy + int(gh * 0.48),
                        "width": int(gw * 0.56),
                        "height": int(gh * 0.50),
                    }
                    bgra = grab_bgra(sct, sub_reg)
                    if bgra is not None:
                        widget = locate_audition_widget(
                            cv2.cvtColor(bgra, cv2.COLOR_BGRA2GRAY), sub_reg["left"], sub_reg["top"], exp_sc
                        )

                    if widget is not None:
                        # Đợi ngắn 120ms cho hiệu ứng trượt mở bảng Audition đứng yên hẳn rồi canh lại tâm X/Y chuẩn xác!
                        if self.stop_event.wait(0.12):
                            break
                        sc = widget["scale"]
                        s_left = max(gx, widget["target_x"] - int(180 * sc))
                        s_right = min(gx + gw, widget["target_x"] + int(140 * sc))
                        if not refresh_target_x(sct, widget, s_left, s_right, gy, gy + gh):
                            # Nếu chỉ là khung hình lướt qua tạm thời -> hủy khóa để dò tiếp, không bị kẹt!
                            widget = None
                            continue

                        self.room_helper.on_dance_started()
                        widget_locked_at = time.monotonic()
                        last_widget_verify = widget_locked_at
                        verify_fail_streak = 0
                        ui_center_x = int(round(widget["target_x"] - 43.5 * sc))
                        is_first_route_of_session = True
                        first_route_ball_start_x = None
                        first_route_moving_since = None
                        waiting_next_route = False
                        arrows_done_this_route = False
                        should_fail_this_route = False
                        pending_seq = None
                        route_ready_after = widget_locked_at + FIRST_PLAY_DELAY_SEC
                        prev_ball_x = None
                        ball_vel = 0.0
                        self.on_log(
                            f"[OK] Đã khóa khung Audition | Đích X={widget['target_x']}, "
                            f"Y={widget['track_y']} (tỉ lệ {sc:.2f}x)"
                        )
                        self.on_status(
                            "Đã khóa khung Audition - Đang nhảy!",
                            "#2ecc71",
                            f"Route: {self.route_count} | Tỉ lệ: {sc:.2f}x | Space sớm: {self.space_lead_px:+.1f}px",
                        )
                        song_scroll_step = 0
                        continue

                    # PHA 1B: Tự động vào phòng (Khách: Tìm phòng Anesthesia -> Tham gia -> Sẵn sàng | Chủ phòng: Tạo phòng -> Chọn Anesthesia -> Bắt đầu)
                    if self.auto_room and now >= next_room_action_at:
                        my_hwnd = self.get_hub_hwnd() if self.get_hub_hwnd else 0
                        if not _is_fivem_foreground(hwnd, my_hwnd):
                            next_room_action_at = now + 0.35
                            self.on_status(
                                "Tạm nhường chuột/phím (Đang ở ngoài FiveM)...",
                                "#fbbf24",
                                f"Route: {self.route_count} | Space sớm: {self.space_lead_px:+.1f}px",
                            )
                            continue

                        full_bgr = grab_bgr(sct, {"left": gx, "top": gy, "width": gw, "height": gh})
                        if full_bgr is not None:
                            if self.auto_room_mode == "join":
                                r_act = self.room_helper.step(
                                    full_bgr, gx, gy, hwnd=hwnd,
                                    can_open=lambda: self._can_open_queen_dance(full_bgr, hwnd),
                                )
                                if r_act == "none":
                                    # Nếu đang ở tab trống 'Bạn chưa tham gia phòng' (có nút xanh TÌM PHÒNG) -> bấm TÌM PHÒNG về danh sách phòng
                                    full_gray = cv2.cvtColor(full_bgr, cv2.COLOR_BGR2GRAY)
                                    sc_tim, _, _, tim_cx, tim_cy = _match_qd_roi(
                                        full_gray, _QD_TIM_PHONG_TMPL, exp_sc, 0.42, 0.46, 0.66, 0.70, exp_sc * mon_dpr
                                    )
                                    if sc_tim >= 0.84:
                                        self.room_helper.on_dance_ended()
                                        nui_mouse_click(gx + tim_cx, gy + tim_cy, hwnd=hwnd)
                                        self.on_log("[Auto Phòng] Chuyển qua Danh Sách Phòng (TÌM PHÒNG)...")
                                        next_room_action_at = time.monotonic() + 0.75
                                    else:
                                        next_room_action_at = now + 0.25
                                else:
                                    next_room_action_at = now + 0.25
                                continue

                            full_gray = cv2.cvtColor(full_bgr, cv2.COLOR_BGR2GRAY)
                            act = inspect_queen_dance_screen(
                                full_gray,
                                gx,
                                gy,
                                exp_sc,
                                target_players=self.auto_room_players,
                                since_tao_phong_sec=(now - last_tao_phong_at),
                                mon_dpr=mon_dpr,
                            )
                            if act is None:
                                next_room_action_at = now + 0.25
                            else:
                                kind = act["action"]
                                if kind == "press_e_arcade":
                                    if not self._can_open_queen_dance(full_bgr, hwnd):
                                        next_room_action_at = time.monotonic() + 0.5
                                        continue
                                    if not tap_key("e", hold=0.06, hwnd=hwnd):
                                        continue
                                    song_scroll_step = 0
                                    next_room_action_at = time.monotonic() + 1.50
                                    self.on_log("[Phòng Nhảy] Thấy [E] MỞ QUEEN DANCE -> Đã nhấn E mở sảnh!")
                                    self.on_status(
                                        "Đã nhấn [E] mở Queen Dance...",
                                        "#38bdf8",
                                        f"Route: {self.route_count} | Space sớm: {self.space_lead_px:+.1f}px",
                                    )
                                elif kind == "create_room":
                                    nui_mouse_click(act["x"], act["y"], hwnd=hwnd)
                                    last_tao_phong_at = time.monotonic()
                                    song_scroll_step = 0
                                    next_room_action_at = last_tao_phong_at + 1.50
                                    self.on_log("[Phòng Nhảy] Đã bấm TẠO PHÒNG!")
                                    self.on_status(
                                        "Đã bấm TẠO PHÒNG...",
                                        "#38bdf8",
                                        f"Route: {self.route_count} | Space sớm: {self.space_lead_px:+.1f}px",
                                    )
                                elif kind == "find_room":
                                    nui_mouse_click(act["x"], act["y"], hwnd=hwnd)
                                    song_scroll_step = 0
                                    next_room_action_at = time.monotonic() + 1.40
                                    self.on_log("[Phòng Nhảy] Chuyển qua Danh Sách Phòng (TÌM PHÒNG)...")
                                elif kind == "scroll_sidebar_up":
                                    nui_wheel_scroll(act["x"], act["y"], notches_delta=8)
                                    next_room_action_at = time.monotonic() + 0.50
                                elif kind == "open_song_dropdown":
                                    nui_mouse_click(act["x"], act["y"], hwnd=hwnd)
                                    song_scroll_step = 0
                                    next_room_action_at = time.monotonic() + 1.25
                                    self.on_log("[Phòng Nhảy] Mở danh sách BÀI HÁT...")
                                    self.on_status(
                                        "Đang mở danh sách BÀI HÁT...",
                                        "#38bdf8",
                                        f"Route: {self.route_count} | Space sớm: {self.space_lead_px:+.1f}px",
                                    )
                                elif kind == "scroll_song_dropdown":
                                    # Giữ nguyên chuột giữa danh sách đang mở: bước 0 kéo về đầu danh sách, sau đó cuộn từng nấc xuống tìm Anesthesia
                                    if song_scroll_step == 0:
                                        nui_wheel_scroll(act["x"], act["y"], notches_delta=18)
                                        song_scroll_step = 1
                                        self.on_log("[Phòng Nhảy] Đang dò từ đầu danh sách tìm bài Anesthesia...")
                                    else:
                                        nui_wheel_scroll(act["x"], act["y"], notches_delta=-3)
                                        song_scroll_step += 1
                                        if song_scroll_step > 16:
                                            song_scroll_step = 0
                                    next_room_action_at = time.monotonic() + 0.28
                                    self.on_status(
                                        f"Đang cuộn tìm bài Anesthesia (bước {song_scroll_step})...",
                                        "#38bdf8",
                                        f"Route: {self.route_count} | Space sớm: {self.space_lead_px:+.1f}px",
                                    )
                                elif kind == "pick_anesthesia":
                                    nui_mouse_click(act["x"], act["y"], hwnd=hwnd)
                                    song_scroll_step = 0
                                    next_room_action_at = time.monotonic() + 1.45
                                    self.on_log("[Phòng Nhảy] Đã tìm thấy & chọn đúng bài: Anesthesia — NCS!")
                                    self.on_status(
                                        "Đã chọn bài Anesthesia — NCS!",
                                        "#38bdf8",
                                        f"Route: {self.route_count} | Space sớm: {self.space_lead_px:+.1f}px",
                                    )
                                elif kind == "wait_players":
                                    song_scroll_step = 0
                                    next_room_action_at = now + 0.30
                                    self.on_status(
                                        f"Chờ đủ người Sẵn Sàng ({act['ready']}/{act['target']})...",
                                        "#38bdf8",
                                        f"Bài: Anesthesia | Route: {self.route_count} | Space sớm: {self.space_lead_px:+.1f}px",
                                    )
                                elif kind == "start_game":
                                    nui_mouse_click(act["x"], act["y"], hwnd=hwnd)
                                    song_scroll_step = 0
                                    next_room_action_at = time.monotonic() + 2.40
                                    self.on_log(
                                        f"[Phòng Nhảy] Đủ {act['ready']}/{act['target']} người sẵn sàng "
                                        f"(Anesthesia) -> Bấm BẮT ĐẦU!"
                                    )
                                    self.on_status(
                                        "Đã bấm BẮT ĐẦU - Chuẩn bị nhảy!",
                                        "#f1c40f",
                                        f"Route: {self.route_count} | Space sớm: {self.space_lead_px:+.1f}px",
                                    )
                    continue

                # PHA 2: Theo dõi thanh nhịp & xử lý mũi tên (có Watchdog tự hồi phục chống kẹt 100%)
                sc = widget["scale"]
                center_ref = ui_center_x if ui_center_x is not None else int(round(widget["target_x"] - 43.5 * sc))

                strip_left = max(gx, min(widget["target_x"] - int(235 * sc), center_ref - int(175 * sc)))
                strip_right = min(gx + gw, max(widget["target_x"] + int(125 * sc), center_ref + int(175 * sc)))

                # Watchdog định kỳ mỗi 0.55s: vừa tự nắn lại tọa độ Y nếu UI dịch chuyển, vừa phát hiện hết bài ngay lập tức!
                if now - last_widget_verify >= 0.55:
                    last_widget_verify = now
                    if refresh_target_x(sct, widget, strip_left, strip_right, gy, gy + gh):
                        verify_fail_streak = 0
                    else:
                        verify_fail_streak += 1
                        if verify_fail_streak >= 2:
                            self.room_helper.on_dance_ended()
                            self.on_log("[*] Khung Audition đã đóng / hết bài -> Tự động chờ bài mới...")
                            self.on_status(
                                "Đang dò khung Audition...",
                                "#2ecc71",
                                f"Route: {self.route_count} | Space sớm: {self.space_lead_px:+.1f}px",
                            )
                            widget = None
                            next_room_action_at = 0.0
                            waiting_next_route = False
                            arrows_done_this_route = False
                            is_first_route_of_session = True
                            continue

                r_outer = max(4, int(round(11.0 * sc)))
                strip_half_h = r_outer + 3

                track_reg = {
                    "left": strip_left,
                    "top": max(gy, widget["track_y"] - strip_half_h),
                    "width": max(40, strip_right - strip_left),
                    "height": strip_half_h * 2 + 1,
                }

                strip_bgr = grab_bgr(sct, track_reg)
                local_bx, _ = detect_ball_x_in_strip(strip_bgr, sc)
                ball_x = (strip_left + local_bx) if local_bx is not None else None

                if ball_x is not None:
                    if prev_ball_x is not None and (now - prev_ball_t) > 0.0005:
                        dx = ball_x - prev_ball_x
                        dt = now - prev_ball_t
                        if 0 <= dx <= max(8, int(45 * sc)) and dt < 0.15:
                            inst_vel = dx / dt
                            ball_vel = inst_vel if ball_vel <= 0 else (0.7 * ball_vel + 0.3 * inst_vel)
                    prev_ball_x = ball_x
                    prev_ball_t = now
                else:
                    prev_ball_x = None

                # Chuyển giao sang route mới (có cơ chế tự mở khóa nếu quá 2.8s mà đã sang bài/lượt mới)
                if waiting_next_route:
                    if now - space_pressed_at < 0.18:
                        self.stop_event.wait(0.004)
                        continue

                    if (ball_x is not None and ball_x < widget["target_x"] - int(40 * sc)) or (now - space_pressed_at > 2.8):
                        refresh_target_x(sct, widget, strip_left, strip_right, gy, gy + gh)
                        waiting_next_route = False
                        arrows_done_this_route = False
                        should_fail_this_route = False
                        pending_seq = None
                        route_ready_after = time.monotonic() + ROUND_SETTLE_SEC
                        ball_vel = 0.0
                    else:
                        self.stop_event.wait(0.004)
                        continue

                # Kiểm tra lượt đầu tiên (đợi qua 3-2-1 + delay 0.22s; tự mở khóa sau 3.1s phòng khi bi ở mép trái tối màu)
                if is_first_route_of_session and not arrows_done_this_route:
                    countdown_elapsed = (now - widget_locked_at) >= 3.1
                    if not countdown_elapsed:
                        if ball_x is None:
                            self.stop_event.wait(0.008)
                            continue
                        if first_route_ball_start_x is None:
                            first_route_ball_start_x = ball_x
                        moved = (ball_x - first_route_ball_start_x) >= max(2, int(2.5 * sc))
                        already_mid_bar = ball_x > (strip_left + int(50 * sc))
                        if not (moved or already_mid_bar):
                            self.stop_event.wait(0.005)
                            continue
                    if first_route_moving_since is None:
                        first_route_moving_since = now
                        if not countdown_elapsed:
                            route_ready_after = max(route_ready_after, now + FIRST_PLAY_DELAY_SEC)

                # Bước A: Đọc mũi tên & nhấn phím
                if not arrows_done_this_route and now >= route_ready_after:
                    if ball_x is None or ball_x < widget["target_x"] - int(22 * sc):
                        arr_left = max(gx, center_ref - int(430 * sc))
                        arr_right = min(gx + gw, center_ref + int(430 * sc))
                        arr_top = max(gy, widget["track_y"] - int(140 * sc))
                        arr_bot = max(arr_top + 16, widget["track_y"] - max(6, int(11 * sc)))
                        arr_reg = {
                            "left": arr_left,
                            "top": arr_top,
                            "width": max(40, arr_right - arr_left),
                            "height": arr_bot - arr_top,
                        }

                        arr_bgr = grab_bgr(sct, arr_reg)
                        seq, details, local_arr_cx = detect_arrows_with_red_reverse(arr_bgr, sc)

                        if seq:
                            if local_arr_cx is not None:
                                ui_center_x = int(round(arr_left + local_arr_cx))
                            if pending_seq != details:
                                pending_seq = details
                                self.stop_event.wait(0.020)
                                continue

                            refresh_target_x(sct, widget, strip_left, strip_right, gy, gy + gh)
                            arrows_log = format_arrow_details(details)
                            red_cnt = sum(1 for _, _, is_r in details if is_r)
                            red_tag = f" ({red_cnt} ĐỎ)" if red_cnt else ""

                            if self.limit_12key_50pct and len(seq) >= TARGET_KEY_COUNT:
                                win_this_12 = decider_12.next_decision()
                                pct = (decider_12.wins_12 / decider_12.total_12) * 100.0
                                if win_this_12:
                                    should_fail_this_route = False
                                    self.on_log(
                                        f"[ROUTE #{self.route_count + 1} | {len(seq)}P THẮNG "
                                        f"({decider_12.wins_12}/{decider_12.total_12}={pct:.0f}%)]{red_tag} {arrows_log}"
                                    )
                                    if not self._press_arrow_list(seq, hwnd=hwnd):
                                        continue
                                else:
                                    should_fail_this_route = True
                                    fail_space_offset_px = float(random.randint(45, 65))
                                    fake_seq = build_human_fail_arrows(seq)
                                    fake_str = " ".join(ARROW_SYMBOLS[k] for k in fake_seq)
                                    self.on_log(
                                        f"[ROUTE #{self.route_count + 1} | {len(seq)}P GIẢ TRƯỢT "
                                        f"({decider_12.wins_12}/{decider_12.total_12}={pct:.0f}%)] {fake_str}"
                                    )
                                    if not self._press_arrow_list(fake_seq, hwnd=hwnd):
                                        continue
                            else:
                                should_fail_this_route = False
                                first_tag = " [ĐẦU +0.2s]" if is_first_route_of_session else ""
                                self.on_log(
                                    f"[ROUTE #{self.route_count + 1}{first_tag} | {len(seq)}P{red_tag}] {arrows_log}"
                                )
                                if not self._press_arrow_list(seq, hwnd=hwnd):
                                    continue

                                if ball_x is not None and ball_x < widget["target_x"] - int(80 * sc):
                                    if self.stop_event.wait(0.160):
                                        break
                                    rem_bgr = grab_bgr(sct, arr_reg)
                                    _, rem_details, _ = detect_arrows_with_red_reverse(rem_bgr, sc)
                                    if rem_details == details:
                                        self.on_log(f" -> UI mở khóa trễ, bấm lại: {arrows_log}")
                                        self._press_arrow_list(seq, hwnd=hwnd)

                            is_first_route_of_session = False
                            arrows_done_this_route = True
                            pending_seq = None
                            continue

                # Bước B: Canh viên bi & nhấn SPACE
                if ball_x is not None:
                    target_x = widget["target_x"]

                    if should_fail_this_route:
                        fail_trigger_x = target_x - fail_space_offset_px * sc
                        if ball_x >= fail_trigger_x:
                            if self.stop_event.is_set() or not tap_key("space", hold=SPACE_HOLD_SEC, hwnd=hwnd):
                                continue
                            self.route_count += 1
                            self.on_log(f" -> [GIẢ MISS SPACE] Bi X={ball_x:.1f} / Đích X={target_x}")
                            self.on_status(
                                "Đã khóa khung Audition - Đang nhảy!",
                                "#2ecc71",
                                f"Route: {self.route_count} | Space sớm: {self.space_lead_px:+.1f}px",
                            )
                            is_first_route_of_session = False
                            waiting_next_route = True
                            arrows_done_this_route = False
                            should_fail_this_route = False
                            pending_seq = None
                            space_pressed_at = time.monotonic()
                            continue
                    else:
                        dynamic_lead = self.space_lead_px * sc + min(10.0 * sc, max(0.0, ball_vel * 0.008))
                        trigger_x = target_x - dynamic_lead

                        if trigger_x <= ball_x <= target_x + max(8, int(16 * sc)):
                            if self.stop_event.is_set() or not tap_key("space", hold=SPACE_HOLD_SEC, hwnd=hwnd):
                                continue
                            self.route_count += 1
                            err_px = ball_x - target_x
                            self.on_log(
                                f" -> [SPACE!] Route #{self.route_count} | lệch {err_px:+.1f}px, v={ball_vel:.0f}px/s"
                            )
                            self.on_status(
                                "Đã khóa khung Audition - Đang nhảy!",
                                "#2ecc71",
                                f"Route: {self.route_count} | Lệch gần nhất: {err_px:+.1f}px | Space sớm: {self.space_lead_px:+.1f}px",
                            )
                            is_first_route_of_session = False
                            waiting_next_route = True
                            arrows_done_this_route = False
                            pending_seq = None
                            space_pressed_at = time.monotonic()
                            continue

                        if ball_x > target_x + max(10, int(18 * sc)):
                            is_first_route_of_session = False
                            waiting_next_route = True
                            arrows_done_this_route = False
                            pending_seq = None
                            space_pressed_at = time.monotonic()
                            continue

                self.stop_event.wait(0.001)
