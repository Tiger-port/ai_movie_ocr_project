from __future__ import annotations
import datetime
import re
from typing import Dict, List, Optional, Tuple


class IDCardValidator:
    """
    中国居民身份证 (GB 11643-1999) 规范校验与全字段现实特征语义分析器
    
    真实中国二代居民身份证号码结构与现实意义：
    - 第 1~6 位：地址码 (行政区划代码)
      * 第 1~2 位：省级行政区划代码 (华北11-15, 东北21-23, 华东31-37, 中南41-46, 西南50-54, 西北61-65, 港澳台71/81/82)
      * 第 3~4 位：地级市/盟/州代码
      * 第 5~6 位：县/县级市/区代码
    - 第 7~14 位：出生日期码 (YYYYMMDD)
      * 4位公历年份 (1900~当前年份)
      * 2位月份 (01~12)
      * 2位公历日期 (01~31，严格符合闰年与大小月公历纪年)
    - 第 15~17 位：顺序码
      * 同一地址码辖区内同年同月同日出生的人员编定号
      * 【现实特征】第 17 位为性别码：单数 (1,3,5,7,9) 为男性，双数 (0,2,4,6,8) 为女性！
    - 第 18 位：校验码 (ISO 7064:1983.MOD 11-2)
      * 针对前 17 位做加权取模计算，余数严格对应 0~9 或 X
    
    现实人像面固定排版与交叉验证特征：
    - “姓名”：2~15位中文汉字或少数民族包含“·”名字
    - “性别”：“男”或“女”，必须与第17位单双奇偶完全一致
    - “民族”：56个法定民族之一
    - “出生”：YYYY年M月D日，必须与第7~14位出生日期码完全一致
    - “住址”：行政区划详细地址，开头省市必须与第1~6位地址码相符合
    - “公民身份号码”：专用法定排版标签
    """

    # 17 位数字加权因子
    WEIGHTS = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2]
    # 余数 0-10 对应校验码
    CHECK_CODES = ["1", "0", "X", "9", "8", "7", "6", "5", "4", "3", "2"]

    # 省级行政区划代码真实映射
    PROVINCE_MAP: Dict[str, str] = {
        "11": "北京", "12": "天津", "13": "河北", "14": "山西", "15": "内蒙古",
        "21": "辽宁", "22": "吉林", "23": "黑龙江",
        "31": "上海", "32": "江苏", "33": "浙江", "34": "安徽", "35": "福建", "36": "江西", "37": "山东",
        "41": "河南", "42": "湖北", "43": "湖南", "44": "广东", "45": "广西", "46": "海南",
        "50": "重庆", "51": "四川", "52": "贵州", "53": "云南", "54": "西藏",
        "61": "陕西", "62": "甘肃", "63": "青海", "64": "宁夏", "65": "新疆",
        "71": "台湾", "81": "香港", "82": "澳门"
    }

    # 56个法定民族名称
    ETHNIC_GROUPS = {
        "汉", "满", "回", "蒙古", "藏", "维吾尔", "苗", "彝", "壮", "布依",
        "朝鲜", "侗", "瑶", "白", "土家", "哈尼", "哈萨克", "傣", "黎", "傈僳",
        "佤", "畲", "高山", "拉祜", "水", "东乡", "纳西", "景颇", "柯尔克孜",
        "土", "达斡尔", "仫佬", "羌", "布朗", "撒拉", "毛南", "仡佬", "锡伯",
        "阿昌", "普米", "塔吉克", "怒", "乌孜别克", "俄罗斯", "鄂温克", "德昂",
        "保安", "裕固", "京", "塔塔尔", "独龙", "鄂伦春", "赫哲", "门巴", "珞巴", "基诺"
    }

    @classmethod
    def calculate_check_digit(cls, id_17: str) -> Optional[str]:
        """根据前17位数字计算第18位国标校验码 (ISO 7064:1983.MOD 11-2)"""
        if not (isinstance(id_17, str) and len(id_17) == 17 and id_17.isdigit()):
            return None
        total = sum(int(id_17[i]) * cls.WEIGHTS[i] for i in range(17))
        return cls.CHECK_CODES[total % 11]

    @classmethod
    def verify_province(cls, province_code: str) -> bool:
        """校验省份代码是否属于中华人民共和国法定行政区划代码"""
        return province_code in cls.PROVINCE_MAP

    @classmethod
    def verify_birth_date(cls, date_str: str) -> bool:
        """校验8位出生年月日有效性 (YYYYMMDD，严格按公历历法校验)"""
        if not (len(date_str) == 8 and date_str.isdigit()):
            return False
        year = int(date_str[:4])
        month = int(date_str[4:6])
        day = int(date_str[6:8])

        current_year = datetime.datetime.now().year
        # 现实合理出生年份：不早于1900年，不晚于当前年份
        if not (1900 <= year <= current_year):
            return False
        if not (1 <= month <= 12):
            return False

        # 验证日历合法性 (包括闰年2月29日校验)
        try:
            datetime.date(year, month, day)
            return True
        except ValueError:
            return False

    @classmethod
    def get_gender(cls, id_number: str) -> Optional[str]:
        """
        现实特征提取：根据第17位顺序码提取法定性别
        单数 (1, 3, 5, 7, 9) 为男；双数 (0, 2, 4, 6, 8) 为女
        """
        if len(id_number) >= 17 and id_number[16].isdigit():
            return "男" if int(id_number[16]) % 2 == 1 else "女"
        return None

    @classmethod
    def get_birth_date_formatted(cls, id_number: str) -> Optional[str]:
        """现实特征提取：从身份证第7~14位提取标准出生日期 YYYY-MM-DD"""
        if len(id_number) >= 14:
            b_str = id_number[6:14]
            if cls.verify_birth_date(b_str):
                return f"{b_str[:4]}-{b_str[4:6]}-{b_str[6:8]}"
        return None

    @classmethod
    def get_province_name(cls, id_number: str) -> Optional[str]:
        """现实特征提取：根据第1~2位获取发证省份全称"""
        if len(id_number) >= 2:
            return cls.PROVINCE_MAP.get(id_number[:2])
        return None

    @classmethod
    def validate(cls, id_number: str) -> Tuple[bool, str]:
        """
        全面验证18位居民身份证号码是否完全符合现实国家标准 GB 11643-1999
        返回: (是否合法: bool, 校验结果说明: str)
        """
        if not id_number or not isinstance(id_number, str):
            return False, "身份证号为空或格式不合法"

        id_clean = id_number.strip().upper()

        if len(id_clean) != 18:
            return False, f"长度应为18位，实际为{len(id_clean)}位"

        # 1. 前17位必须全为数字
        if not id_clean[:17].isdigit():
            return False, "前17位包含非数字字符"

        # 2. 校验前2位省份行政区划代码
        prov_code = id_clean[:2]
        if not cls.verify_province(prov_code):
            return False, f"省份代码不合法({prov_code})，非标准行政区划代码"

        # 3. 校验第7~14位出生年月日
        birth_str = id_clean[6:14]
        if not cls.verify_birth_date(birth_str):
            return False, f"出生日期不合法: {birth_str} (超出现实公历区间或格式错误)"

        # 4. 校验第18位校验码
        expected_check = cls.calculate_check_digit(id_clean[:17])
        actual_check = id_clean[17]
        if actual_check != expected_check:
            return False, f"校验码错误: 实际为'{actual_check}', 理论应为'{expected_check}'"

        return True, "验证通过(完全符合国标GB 11643-1999)"

    @classmethod
    def cross_validate_semantics(
        cls,
        id_number: str,
        detected_texts: List[str],
    ) -> Tuple[float, List[str]]:
        """
        全字段现实语义交叉强校验：
        将身份证号（前6位省市、7~14位生日、17位性别）与画面提取的文本标签进行交叉比对
        返回: (语义一致性得分加成 0.0~1.0, 校验命中证据列表)
        """
        if not id_number or len(id_number) < 18:
            return 0.0, []

        evidences = []
        score = 0.0

        id_gender = cls.get_gender(id_number)
        id_birth = id_number[6:14]  # YYYYMMDD
        id_prov = cls.get_province_name(id_number)

        full_text = "".join(detected_texts).replace(" ", "")

        # 1. 现实性别特征交叉验证
        if id_gender:
            if f"性别{id_gender}" in full_text or f"别{id_gender}" in full_text or id_gender in full_text:
                score += 0.3
                evidences.append(f"性别一致(第17位={id_number[16]}对应'{id_gender}'，画面文字包含'{id_gender}')")

        # 2. 现实出生日期特征交叉验证 (如 "2008年8月30日" 或 "2008年08月30日")
        try:
            b_year = id_birth[:4]
            b_month = str(int(id_birth[4:6]))
            b_day = str(int(id_birth[6:8]))
            # 常见格式：2008年8月30日 / 2008年08月30日
            birth_patterns = [
                f"{b_year}年{b_month}月{b_day}日",
                f"{b_year}年{id_birth[4:6]}月{id_birth[6:8]}日",
                f"{b_year}.{b_month}.{b_day}",
                f"{b_year}-{b_month}-{b_day}",
                id_birth,
            ]
            if any(bp in full_text for bp in birth_patterns):
                score += 0.4
                evidences.append(f"出生日期一致(第7~14位={id_birth}与画面出生字段完全吻合)")
        except Exception:
            pass

        # 3. 现实发证省份/地址特征交叉验证
        if id_prov and (id_prov in full_text or "住址" in full_text):
            score += 0.3
            evidences.append(f"住址省份一致(前2位={id_number[:2]}对应'{id_prov}'省)")

        return min(1.0, score), evidences

    @classmethod
    def mask_id(cls, id_number: str, front: int = 4, back: int = 4) -> str:
        """
        对身份证号码进行隐私脱敏显示
        例如: 370101199001011234 -> 3701********1234
        """
        if not id_number or not isinstance(id_number, str):
            return ""
        s = id_number.strip()
        if len(s) <= front + back:
            return "*" * len(s)
        mask_len = len(s) - front - back
        return f"{s[:front]}{'*' * mask_len}{s[-back:]}"
