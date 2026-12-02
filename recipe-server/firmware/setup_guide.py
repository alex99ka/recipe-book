r"""The friend's Hebrew setup guide: friend/setup-guide.pdf (A4, 2 pages).

    ..\server\.venv\Scripts\python setup_guide.py

It holds the hotspot password and the setup screen (setup_screen.py), so the
PDF is git-ignored. Chrome prints it, since it lays out the Hebrew.
"""
import base64
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from setup_screen import CHROME, HERE, ap_password

FONT = HERE.parent / "server" / "static" / "fonts" / "Heebo.ttf"

PAGE = """<!doctype html><html lang="he" dir="rtl"><meta charset="utf-8">
<style>
@font-face {{ font-family: H; src: url(data:font/ttf;base64,{font}); }}
@page {{ size: A4; margin: 16mm 15mm; }}
body {{ font-family: H; font-size: 12.5pt; line-height: 1.5; color: #111; }}
h1 {{ font-size: 22pt; margin: 0 0 2mm; }}
h2 {{ font-size: 15pt; margin: 7mm 0 2mm; border-bottom: 2px solid #111; padding-bottom: 1mm; }}
.lead {{ color: #444; margin: 0 0 4mm; }}
ol, ul {{ margin: 0; padding-inline-start: 7mm; }} li {{ margin-bottom: 1.6mm; }}
.box {{ border: 2px solid #111; border-radius: 3mm; padding: 2.5mm 4mm; margin: 2mm 0; direction: ltr; text-align: left;
        font-size: 13pt; display: table; margin-inline-start: 0; }}
.box b {{ font-size: 14pt; }}
.shot {{ width: 95mm; border: 1px solid #999; display: block; margin: 3mm auto 1mm; }}
.cap {{ text-align: center; color: #555; font-size: 10.5pt; }}
table {{ break-inside: avoid; border-collapse: collapse; width: 100%; margin-top: 2mm; }}
td {{ border: 1px solid #bbb; padding: 1.5mm 3mm; vertical-align: top; }}
td:first-child {{ width: 30mm; font-weight: 700; white-space: nowrap; }}
.tip {{ background: #f2f2f2; border-radius: 2mm; padding: 2.5mm 4mm; margin-top: 3mm; }}
.page {{ page-break-before: always; }}
</style>
<h1>מסך ספר המתכונים: התקנה בבית</h1>
<p class="lead">מסך דיו אלקטרוני שמציג מתכונים מספר המתכונים שלכם. כל מה שצריך: Wi-Fi בבית וטלפון. 10 דקות בערך.</p>

<h2>לפני שמתחילים</h2>
<ol>
<li><b>האפליקציה:</b> אלכס ישלח לכם קישור הזמנה. פותחים אותו בטלפון ונכנסים עם חשבון Google. (אפשר גם באתר alex-recipe-book.web.app)</li>
<li><b>הסוללה:</b> אם המסך היה הרבה זמן בקופסה, מטעינים אותו קודם בכבל USB-C.</li>
<li><b>הכפתורים:</b> על הלוח בגב המסך יש שלושה כפתורים, ולידם כתוב KEY1, KEY2 ו-KEY3.</li>
</ol>

<h2>שלב 1: חיבור ל-Wi-Fi</h2>
<ol>
<li>לוחצים על כפתור כלשהו. המסך מציג את מסך ההתקנה (בתמונה למטה).
  <br>לא מופיע? לוחצים על <b>KEY1 ומחזיקים 10 שניות</b>, עד שהמסך מתחלף.</li>
<li>בטלפון, פותחים את הגדרות ה-Wi-Fi ומתחברים לרשת של המסך (או סורקים במצלמה את הקוד שעל המסך):
  <div class="box">Wi-Fi: <b>Recipe-Book-Setup</b><br>Password: <b>{password}</b></div></li>
<li>המסך מתחלף ל<b>„הטלפון מחובר למסך”</b>, ובטלפון נפתח דף. בוחרים בו את ה-Wi-Fi של הבית, מקלידים את הסיסמה שלו, ושומרים.
  <br>הדף לא נפתח? סורקים את הקוד שעל המסך, או פותחים בדפדפן את הכתובת <b>192.168.4.1</b></li>
<li>הטלפון חוזר לבד ל-Wi-Fi של הבית, והמסך מתחבר. בטלפון אולי תופיע שגיאה (למשל ERR_NETWORK_CHANGED): זה תקין, מסתכלים על המסך. אחרי חצי דקה בערך המסך מציג קוד בן 6 ספרות וקוד QR.</li>
</ol>
<img class="shot" src="data:image/png;base64,{img}">
<div class="cap">מסך ההתקנה</div>

<h2 class="page">לא רואים את הרשת Recipe-Book-Setup בטלפון?</h2>
<ol>
<li><b>המסך לא מציג את מסך ההתקנה?</b> אחרי 20 דקות בלי התקנה המסך נרדם והרשת נכבית. לוחצים על כפתור ומחכים כ-15 שניות.
  עדיין לא? מחזיקים <b>KEY1 עשר שניות</b> ומשחררים, ומחכים שמסך ההתקנה יופיע.</li>
<li><b>מרעננים את רשימת הרשתות:</b> מכבים ומדליקים את ה-Wi-Fi בטלפון, ומחכים חצי דקה. עומדים ליד המסך.</li>
<li><b>סורקים את הקוד שעל המסך</b> במצלמת הטלפון: הטלפון מתחבר לרשת בלי לחפש אותה ברשימה.</li>
<li><b>הטלפון מתנתק לבד או כותב „אין חיבור לאינטרנט”?</b> זה תקין, לרשת של המסך אין אינטרנט. בוחרים <b>„להישאר מחובר”</b> / „Keep connected”, ומכבים לרגע את הנתונים הסלולריים אם הדף לא נפתח.</li>
<li><b>המסך לא מגיב בכלל?</b> הסוללה כנראה ריקה: מחברים כבל USB-C לחצי שעה ומנסים שוב.</li>
</ol>

<h2>לא רואים את ה-Wi-Fi של הבית בדף ההגדרה?</h2>
<ol>
<li>המסך מתחבר רק לרשת <b>2.4GHz</b>. רשת שהיא 5GHz בלבד (לפעמים שמה נגמר ב-5G) לא תופיע. בוחרים את הרשת של הבית בלי ה-5G, או מפעילים 2.4GHz בראוטר.</li>
<li>רשת מוסתרת? מקלידים את השם שלה ידנית בדף.</li>
<li>המסך רחוק מהראוטר? מקרבים אותו לראוטר להתקנה, ואחר כך מחזירים למטבח.</li>
<li>טעיתם בסיסמה? המסך לא יציג קוד. מחכים דקה, מתחברים שוב ל-Recipe-Book-Setup ומקלידים מחדש. הרשת לא חוזרת? מחזיקים KEY1 עשר שניות.</li>
</ol>

<h2>שלב 2: חיבור המסך לספר שלכם</h2>
<ol>
<li>סורקים את קוד ה-QR שעל המסך במצלמת הטלפון. האפליקציה נפתחת ומחברת את המסך.</li>
<li>או, באפליקציה: לוחצים על גלגל השיניים (<b>הגדרות</b>) ← <b>המסך במטבח</b> ← <b>חיבור מסך עם קוד</b>, ומקלידים את 6 הספרות.</li>
<li>הקוד תקף 30 דקות. נגמר הזמן? לוחצים על כפתור במסך ומופיע קוד חדש.</li>
</ol>
<p>מכאן והלאה, כל ההגדרות של המסך נמצאות באפליקציה ב<b>הגדרות ← המסך במטבח</b>.</p>

<h2>שימוש יומיומי</h2>
<ol>
<li>באפליקציה פותחים מתכון ולוחצים <b>הצגה במסך</b>.</li>
<li>במסך לוחצים <b>KEY1</b>: המתכון מופיע.</li>
</ol>
<table>
<tr><td>KEY1</td><td>טוען את המתכון שבחרתם באפליקציה, מהעמוד הראשון</td></tr>
<tr><td>KEY2</td><td>העמוד הקודם</td></tr>
<tr><td>KEY3</td><td>העמוד הבא</td></tr>
<tr><td>KEY1 ל-10 שניות</td><td>התקנה מחדש: שוכח את ה-Wi-Fi ומתחיל משלב 1</td></tr>
</table>
<p>המסך ישן רוב הזמן כדי לחסוך בסוללה, והתמונה נשארת עליו גם בלי חשמל. לחיצה על כפתור מעירה אותו. אחרי שעה וחצי בלי שימוש הוא מציג את מסך המנוחה.</p>

<h2>טקסט או תמונה במסך, מתי שרוצים</h2>
<p>אפשר לשים על המסך הודעה או תמונה לזמן שבוחרים (מ-5 שניות ועד 24 שעות). אחר כך המסך חוזר לבד למה שהיה עליו.</p>
<ol>
<li>באפליקציה: <b>הגדרות ← המסך במטבח ← הודעה במסך</b>.</li>
<li><b>טקסט:</b> כותבים ב<b>„מה לכתוב על המסך”</b>. אפשר לבחור <b>גופן</b>, <b>גודל</b> (באוטומטי הטקסט הכי גדול שנכנס) ו<b>מודגש</b>. מומלץ להשאיר <b>מודגש</b>: על המסך הזה טקסט עבה נראה הכי טוב.</li>
<li><b>תמונה:</b> לוחצים <b>„או תמונה במקום טקסט”</b> ובוחרים תמונה מהטלפון. מזיזים ומגדילים בשתי אצבעות את מה שיופיע במסך.
  <br>רוצים רק את הנושא, בלי הרקע (למשל כלב או עוגה)? מסמנים <b>להסיר את הרקע</b> ומחכים כמה שניות. משהו נמחק בטעות? <b>לתקן מה נמחק</b>: מעבירים אצבע, באדום מה שיימחק, ולוחצים <b>סיום</b>.</li>
<li><b>למשך:</b> מקלידים מספר ובוחרים <b>שניות</b> או <b>דקות</b>.</li>
<li>לוחצים <b>תצוגה מקדימה</b> כדי לראות בדיוק מה יופיע (בשחור-לבן), ואז <b>שליחה למסך</b>.</li>
<li>ההודעה מופיעה כשהמסך מתעורר: <b>לוחצים על כפתור כלשהו במסך</b> כדי לראות אותה מיד, אחרת היא תופיע תוך חצי שעה.</li>
<li>רוצים להוריד אותה לפני הזמן? באותו מקום לוחצים <b>ביטול ההודעה</b>, או לוחצים על כפתור במסך.</li>
</ol>

<h2>יומנים במסך המנוחה</h2>
<p>מסך המנוחה מציג את השעה, מזג האוויר והאירועים הקרובים מהיומנים שלכם (Google, iPhone או כל יומן עם כתובת ICS). מוסיפים יומנים <b>אחרי</b> שהמסך חובר לספר שלכם (שלב 2).</p>
<ol>
<li><b>מעתיקים את כתובת היומן</b> מיומן Google. זה עובד רק באתר, לא באפליקציית היומן: במחשב (או בדפדפן בטלפון, במצב „גרסת מחשב”) נכנסים ל-<b>calendar.google.com</b>.</li>
<li>לוחצים על גלגל השיניים ← <b>הגדרות</b>. בצד, תחת <b>„הגדרות של היומנים שלי”</b>, לוחצים על שם היומן.</li>
<li>גוללים אל <b>„שילוב יומן”</b> ומעתיקים את <b>„כתובת סודית בפורמט iCal”</b> (מתחילה ב-https ונגמרת ב-.ics). שולחים אותה לעצמכם לטלפון, למשל בוואטסאפ.</li>
<li>באפליקציה: <b>הגדרות ← המסך במטבח ← יומנים ← הוספת יומן</b>. מדביקים את הכתובת ולוחצים <b>הבא</b>.</li>
<li>נותנים ליומן שם קצר (למשל: בית, עבודה) ולוחצים <b>הוספה</b>. האפליקציה מראה כמה אירועים מצאה בחודש הקרוב.</li>
<li>עוד יומן? חוזרים על השלבים. אפשר גם לשנות שם או להסיר יומן מאותה רשימה. ההסרה לא מוחקת את היומן עצמו.</li>
<li>לראות עכשיו: <b>הגדרות ← המסך במטבח ← מעבר למסך המנוחה</b>, ואז לוחצים על כפתור במסך.</li>
</ol>
<div class="tip">את הכתובת הסודית לא משתפים עם אף אחד: מי שיש לו אותה רואה את כל היומן.</div>

<h2>שאלות</h2>
<ul>
<li><b>החלפתם ראוטר, סיסמה או דירה?</b> מחזיקים KEY1 עשר שניות וחוזרים על שלב 1. גם שלב 2 חוזר: המסך יציג קוד חדש.</li>
<li><b>הפסקת חשמל, או שהראוטר התחיל מחדש?</b> לא צריך לעשות כלום. המסך מתחבר לבד בלחיצה הבאה.</li>
<li><b>עדכונים?</b> מתקינים את עצמם. כשיש גרסה חדשה, המסך מוריד אותה באחת ההתעוררויות שלו (דקה בערך), ובינתיים התמונה לא משתנה. עדכון לא קורה כשהסוללה כמעט ריקה: מטעינים והוא יקרה.</li>
<li><b>המסך לא מגיב?</b> לוחצים על כפתור ומחכים כמה שניות. אם הסוללה ריקה, מטעינים בכבל USB-C.</li>
<li><b>במסך ההתקנה ולא סיימתם?</b> אחרי 20 דקות המסך נרדם. לחיצה על כפתור מחזירה אותו למסך ההתקנה.</li>
</ul>
<div class="tip">משהו לא עובד? שלחו לאלכס תמונה של המסך.</div>
"""


def main():
    screen = HERE / "setup-screen.png"
    if not screen.exists():
        subprocess.run([sys.executable, str(HERE / "setup_screen.py")], check=True)
    chrome = next(c for c in CHROME if Path(c).exists())
    page = PAGE.format(password=ap_password(), img=base64.b64encode(screen.read_bytes()).decode(),
                       font=base64.b64encode(FONT.read_bytes()).decode())
    out = HERE / "friend" / "setup-guide.pdf"
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "guide.html"
        src.write_text(page, encoding="utf-8")
        subprocess.run([chrome, "--headless", "--disable-gpu", "--no-pdf-header-footer",
                        f"--user-data-dir={tmp}/profile", f"--print-to-pdf={tmp}/guide.pdf", src.as_uri()],
                       check=True, capture_output=True)
        # Chrome exits 0 even when it can't write a PDF that a viewer holds open.
        shutil.copyfile(Path(tmp) / "guide.pdf", out)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
