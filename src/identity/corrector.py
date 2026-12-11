import re
from typing import List, Optional, Set, Tuple
from .validator import IDCardValidator


class IDCardCorrector:
    """
    身份证 OCR 形近字符定向纠错器
    - 解决 OCR 常见的 0/O, 1/I, 8/B, X/K 等字符混淆
    - 基于 ISO 7064:1983.MOD 11-2 校验码与出生日期双重约束验证修复合法性
    - 绝不无依据强行猜测，仅在规则闭环时产出可信修复
    """

    # 前17位非数字字符混淆映射
    DIGIT_CONFUSION_MAP = {
        "O": "0", "o": "0", "D": "0", "Q": "0",
        "I": "1", "l": "1", "|": "1", "i": "1", "]": "1", "[": "1",
        "Z": "2", "z": "2",
        "S": "5", "s": "5",
        "B": "8", "b": "8",
        "G": "6",
    }

    # 数字间易混淆字典 (在 MOD 11-2 校验不通过时做单字容错推导)
    NUMERIC_AMBIGUITY_MAP = {
        "0": ["8", "6"],
        "8": ["0", "3", "9"],
        "1": ["7"],
        "7": ["1"],
        "2": ["7"],
        "3": ["8"],
        "5": ["6"],
        "6": ["5", "0"],
        "9": ["8"],
    }

    # 第18位校验位混淆映射
    CHECK_DIGIT_MAP = {
        "k": "X", "K": "X", "x": "X", "*": "X", "+": "X", "v": "V",
    }

    @classmethod
    def clean_raw_string(cls, raw: str) -> str:
        """清理 raw OCR 字符串中的无效分隔符、空格等"""
        if not raw:
            return ""
        # 移除空格、破折号、冒号等
        cleaned = re.sub(r"[\s\-\:\.\,\_]+", "", raw.strip())
        return cleaned

    @classmethod
    def correct(cls, raw_text: str) -> Tuple[Optional[str], float, str]:
        """
        对输入的 OCR 身份证字符串执行定向纠错
        返回: (修正后的号码: Optional[str], 置信度加权: float, 说明: str)
        """
        cleaned = cls.clean_raw_string(raw_text)
        if len(cleaned) < 17 or len(cleaned) > 19:
            return None, 0.0, f"长度异常({len(cleaned)})"

        # 如果恰好 18 位且直接合法
        is_valid, msg = IDCardValidator.validate(cleaned)
        if is_valid:
            return cleaned.upper(), 1.0, "原始号码校验通过"

        # 尝试 1：针对包含非数字字母的 18 位做形近字替换
        if len(cleaned) == 18:
            chars = list(cleaned)
            changed_count = 0
            # 修正前 17 位
            for i in range(17):
                if not chars[i].isdigit():
                    if chars[i] in cls.DIGIT_CONFUSION_MAP:
                        chars[i] = cls.DIGIT_CONFUSION_MAP[chars[i]]
                        changed_count += 1
            # 修正第 18 位
            last_char = chars[17]
            if last_char in cls.CHECK_DIGIT_MAP:
                chars[17] = cls.CHECK_DIGIT_MAP[last_char]
                changed_count += 1
            elif not (last_char.isdigit() or last_char.upper() == "X"):
                if last_char in cls.DIGIT_CONFUSION_MAP:
                    chars[17] = cls.DIGIT_CONFUSION_MAP[last_char]
                    changed_count += 1

            candidate = "".join(chars).upper()
            is_valid, _ = IDCardValidator.validate(candidate)
            if is_valid and changed_count > 0:
                confidence = max(0.70, 1.0 - (changed_count * 0.1))
                return candidate, confidence, f"形近字母纠错通过(修复{changed_count}处)"

        # 尝试 2：若前 17 位为纯数字，但第 18 位丢失或错乱，使用校验码补全
        if len(cleaned) == 17 and cleaned.isdigit():
            expected_18 = IDCardValidator.calculate_check_digit(cleaned)
            if expected_18 and IDCardValidator.verify_birth_date(cleaned[6:14]):
                candidate = cleaned + expected_18
                return candidate, 0.85, "根据前17位数字由MOD 11-2推导补全末位校验码"

        # 尝试 3：若 18 位均为数字/X，但校验和错误，尝试单字数字混淆枚举 (最多只允许1处混淆)
        if len(cleaned) == 18 and cleaned[:17].isdigit():
            expected_18 = IDCardValidator.calculate_check_digit(cleaned[:17])
            # 如果仅仅是第18位被识错为其他数字（如将 X 识别为 7 或相反）
            if expected_18 and IDCardValidator.verify_birth_date(cleaned[6:14]):
                # 末位直接校正为理论校验码
                candidate = cleaned[:17] + expected_18
                return candidate, 0.80, "末位校验码单字校正"

            # 遍历前17位的单字歧义
            valid_repaired: List[str] = []
            for idx in range(17):
                orig_c = cleaned[idx]
                if orig_c in cls.NUMERIC_AMBIGUITY_MAP:
                    for alt in cls.NUMERIC_AMBIGUITY_MAP[orig_c]:
                        trial = cleaned[:idx] + alt + cleaned[idx+1:]
                        if IDCardValidator.validate(trial)[0]:
                            valid_repaired.append(trial)

            # 仅当有且仅有唯一合法修复方案时才采纳，杜绝歧义猜谜
            if len(valid_repaired) == 1:
                return valid_repaired[0], 0.75, "单字符数字形近模糊校验恢复"

        return None, 0.0, "无法可靠纠错，需进入人工复核"

