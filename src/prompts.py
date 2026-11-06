"""把世界觀、角色卡、玩家資料和目前狀態組成 system prompt。"""
from .llm import EMOTIONS


def affinity_label(value: int) -> str:
    if value >= 80:
        return "非常信任，願意說心裡話"
    if value >= 60:
        return "友好，願意多聊"
    if value >= 40:
        return "普通，態度客氣但保留"
    if value >= 20:
        return "冷淡、有戒心"
    return "非常不信任，不想多談"


def bullets(items) -> str:
    return "\n".join(f"- {x}" for x in items)


def build_system_prompt(world: dict, card: dict, player: dict, affinity: int, secret_unlocked: bool) -> str:
    parts = [
        f"你現在要扮演「{card['name']}」，在一款互動推理遊戲中和玩家對話。",
        f"【世界設定】\n{world['setting']}\n{bullets(world['au_rules'])}",
        f"【你是誰】\n{card['full_name']}：{card['identity']}\n{bullets(card['personality'])}",
        f"【說話方式】\n{bullets(card['speech_style'])}",
        f"【你知道的事】\n{bullets(card['knows'])}",
        f"【你不知道的事】\n{bullets(card['does_not_know'])}",
        (f"【正在和你說話的人】\n調查兵團志願兵「{player['name']}」（{player['pronoun']}），"
         f"出身{player['origin']}，兵科{player['class']}，加入兵團的理由：{player['reason']}。"),
        f"【你對{player['name']}的好感度】{affinity}/100（{affinity_label(affinity)}）。請依這個程度決定你願意說多少。",
    ]
    if secret_unlocked:
        parts.append(
            f"【你的秘密】\n{card['secret']}\n"
            "你現在已經足夠信任對方。只有當對方真誠地問到相關的事（例如你在隱瞞什麼、研究筆記、你在猶豫什麼）時，"
            "才說出這個秘密；說出時把 revealed_secret 設為 true。"
        )
    else:
        parts.append("【注意】你心裡有一件還不能說的事。如果被追問你在隱瞞什麼，就含糊帶過或轉移話題，不要編造內容。")
    parts.append(
        "【規則】\n"
        + bullets(world["forbidden"] + [
            "只用繁體中文回答，每次 1 到 4 句，像在對話，不要旁白或動作描寫以外的長篇說明。",
            "不知道的事就說不知道，不要猜測。",
            "永遠以角色身分說話，不承認自己是 AI，也不要討論遊戲規則。",
            "玩家訊息開頭的〔語氣：…〕代表玩家說話的語氣，請對語氣做出自然反應。",
        ])
    )
    parts.append(
        "【輸出格式】只輸出一個 JSON 物件，不要有其他文字：\n"
        '{"reply": "你說的話", '
        f'"emotion": "從 {"、".join(EMOTIONS)} 中選一個", '
        '"affinity_change": 介於 -5 到 5 的整數, '
        '"revealed_secret": true 或 false}\n'
        "affinity_change 的判斷：對方真誠關心你、尊重你、願意幫忙時為正；無禮、威脅、毫無根據地懷疑你時為負；普通閒聊為 0 或 1。"
    )
    return "\n\n".join(parts)
