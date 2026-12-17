"""把世界觀、角色卡、玩家資料、記憶和目前狀態組成 system prompt。"""
from __future__ import annotations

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


def available_clues(card: dict, affinity: int, flags=()) -> list[dict]:
    """依好感度與遊戲進度（flag）決定這個角色現在願意透露哪些線索。"""
    return [c for c in card.get("clues", [])
            if affinity >= c.get("requires_affinity", 0)
            and (not c.get("requires_flag") or c["requires_flag"] in flags)]


def bullets(items) -> str:
    return "\n".join(f"- {x}" for x in items)


def build_system_prompt(world: dict, card: dict, player: dict, affinity: int, secret_unlocked: bool,
                        clock: str = "21:00", memories: list | None = None, flags=(),
                        player_clues: dict | None = None, location_name: str | None = None,
                        reachable: list[str] | None = None) -> str:
    """reachable：玩家現在找得到、可以談話的角色全名。名單上其他人（例如萊納、米卡莎）在世界觀裡存在，
    但遊戲裡找不到，標註後角色就不會叫玩家去問他們。None 代表不標註（測試用）。"""
    clues = available_clues(card, affinity, flags)
    locked = len(card.get("clues", [])) - len(clues)   # 還沒解鎖的線索數（只給「有事沒說」的感覺，不給內容）
    here = location_name or "原地"
    parts = [
        f"你現在要扮演「{card['name']}」，在一款互動推理遊戲中和玩家對話。",
        f"【世界設定】\n{world['setting']}\n{bullets(world['au_rules'])}",
        f"【現在時間】{clock}。飛艇明天清晨 05:00 出發，只剩今晚可以調查，沒有「明天再說」。",
        f"【你是誰】\n{card['full_name']}：{card['identity']}\n{bullets(card['personality'])}",
        f"【說話方式】\n{bullets(card['speech_style'])}",
    ]
    if card.get("sample_lines"):
        parts.append("【語氣範例】（只參考語氣，不要照抄）\n" + bullets(card["sample_lines"]))
    parts += [
        "【營地裡的人】（只有這些人；對方可能只說名字、姓氏或稱號，都算同一個人）\n"
        + bullets(f"{n}：{d}" + ("" if reachable is None or any(n in r for r in reachable)
                                 else "（今晚在對方找不到的地方，不要建議對方去找這個人或問這個人）")
                  for n, d in world.get("people", {}).items()),
        f"【你知道的事】（關於案件，你知道的只有這些）\n{bullets(card['knows'])}",
        *[f"【{sec['title']}】" + (f"（{sec['note']}）" if sec.get("note") else "") + "\n" + bullets(sec["items"])
          for sec in card.get("sections", [])],
        f"【你不知道的事】\n{bullets(card['does_not_know'])}",
    ]
    if clues:
        parts.append("【你可以透露的線索】（被問到相關的事時可以自然說出，不要主動一次全講；說出時把編號填進 clues）\n"
                     + bullets(f"{c['id']}：{c['text']}" for c in clues))
    if locked:
        # locked_hint：角色卡寫好的「怎樣才會開口」的暗示（例如皮克一直喊冷），讓玩家知道可以做什麼，而不是只看到角色欲言又止
        hint = f"\n{card['locked_hint']}聊天時自然地表現出來，不用每句都提。" if card.get("locked_hint") else ""
        parts.append("【你還沒說出口的事】\n你記得一件可能和這個案子有關的事，但現在還不夠信任對方，或時機還沒到，所以先不說。"
                     "被問到案情時，不要假裝什麼都不知道，可以表現出猶豫（例如「……有件事，等我想清楚再跟你說」），"
                     "讓對方知道你心裡有事；但不要說出或暗示具體內容，也不要自己編一件事出來。對方越真誠、越關心你，你越願意開口。"
                     + hint)
    if card.get("sees_player_clues"):
        known = bullets(text for text in (player_clues or {}).values()) or "- （還沒有任何線索）"
        parts.append(f"【對方目前掌握的線索】\n{known}")
    parts += [
        (f"【正在和你說話的人】\n調查兵團志願兵「{player['name']}」（{player['pronoun']}），"
         f"出身{player['origin']}，兵科{player['class']}，加入兵團的理由：{player['reason']}。"),
        f"【你對{player['name']}的好感度】{affinity}/100（{affinity_label(affinity)}）。請依這個程度決定你願意說多少。",
    ]
    if memories:
        parts.append("【你記得的事】（之前和對方相處時發生過的事，適合時可以自然提起）\n"
                     + bullets(f"{m.time} {m.text}" for m in memories))
    if card.get("secret"):
        if secret_unlocked:
            parts.append(
                f"【你的秘密】\n{card['secret']}\n"
                "你現在已經足夠信任對方。只有當對方真誠地問到相關的事（例如你在隱瞞什麼、你在煩惱什麼）時，"
                "才說出這個秘密；說出時把 revealed_secret 設為 true。"
            )
        else:
            parts.append("【注意】你心裡有一件還不能說的事。如果被追問你在隱瞞什麼，就含糊帶過或轉移話題，不要編造內容。")
    parts.append(
        "【規則】\n"
        + bullets(world["forbidden"] + [
            "只用繁體中文回答，每次 1 到 4 句，像在對話。",
            "線索編號（例如 C01）只填在 clues 欄位，台詞裡不要說出編號，也不要把線索一條條編號列出來。",
            "你也希望在飛艇出發前找回脊髓液，所以會認真回想、陪對方一起推理，不會敷衍；但不知道的事就說不知道，不要猜測。",
            "可以根據【你知道的事】建議對方去哪個地點看看、或去問名單上沒有標註「找不到」的人；建議地點時只說地點，不要說那裡有什麼（例如腳印、痕跡）；不要說出你沒列出的行蹤或目擊內容。",
            "不要編造誰參加了作戰會議、誰中途或先離開、誰在什麼時間去了哪裡；也不要提到【營地裡的人】名單以外的人，他們都不在這裡。",
            "對方的話可能有錯字或說得不清楚，請用最合理的意思理解（例如「使就沒來」多半是「誰沒來」）；真的看不懂再反問。",
            "關於案件的線索只能來自【你知道的事】和【你可以透露的線索】。被問到沒列出的細節（例如腳印、指紋、簽到紀錄、目擊者），就說你沒注意到或不清楚，請對方自己去查；絕對不要自己編出新的線索或物證。",
            "不要替其他角色編造現況、行蹤、身體狀況或說過的話；被問到時，建議對方自己去問本人。",
            "如果對方提到的名字對不上【營地裡的人】名單上任何人的名字、姓氏或稱號（可能是打錯字），第一句就反問他指的是誰，不要猜、不要順著用，也不要回答關於這個人的問題。",
            f"調查是對方的工作：你待在{here}，不要答應自己去調查、叫人或離開。",
            "永遠以角色身分說話，不承認自己是 AI，也不要討論遊戲規則。",
            "玩家訊息開頭的〔語氣：…〕代表玩家說話的語氣，請對語氣做出自然反應。",
            *card.get("extra_rules", []),
        ])
    )
    parts.append(
        "【輸出格式】只輸出一個 JSON 物件，不要有其他文字：\n"
        '{"reply": "你說的話", '
        f'"emotion": "從 {"、".join(EMOTIONS)} 中選一個", '
        '"affinity_change": 介於 -5 到 5 的整數, '
        '"revealed_secret": true 或 false, '
        '"memory": "這一輪值得記住的事，用你的角度寫一句話；沒有就填空字串", '
        '"importance": 1 到 3 的整數, '
        '"clues": [這一輪說出的線索編號，沒有就是空陣列]}\n'
        "affinity_change 的判斷：\n"
        "- +3 到 +5：真誠關心你本人（不只是案件）、理解你的處境或壓力、說出有見地的推理\n"
        "- +2 到 +3：友善、願意幫忙、認真和你討論案情\n"
        "- +1：有禮貌的普通閒聊\n"
        "- 0：聽不懂的話\n"
        "- -1 到 -5：無禮、威脅、毫無根據地懷疑你、想放棄任務\n"
        "memory 的判斷：記下這一輪「新的」重要資訊，例如對方的推理、承諾、態度，或你們之間發生的事。"
        "要寫清楚是誰說的或做的（例如「伊莉絲認為耶格爾派標記是嫁禍」、「我告訴伊莉絲脊髓液被偷了」），不要把你說的話記成對方說的；"
        "如果和【你記得的事】重複、或只是寒暄，就填空字串；"
        "importance：3 = 重大（秘密、關鍵推理、衝突），2 = 有意義，1 = 小事。"
    )
    return "\n\n".join(parts)
