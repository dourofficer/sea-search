"""Wikidata properties usable as path hops, with per-language keyword cues.

A hop (S, pid, O|value) is accepted on a page only if the object's name (or the date/number)
occurs there AND one of the pid's keywords for the page language occurs close by (same
sentence-ish window). Keywords are matched on `names.norm` text (case- and diacritic-free), so
Vietnamese keywords are written without diacritics.

Properties whose value changes over time (heads of state, CEOs, coaches, population...) are
deliberately absent or only usable when Wikidata has exactly one value without end date.
"""
from __future__ import annotations

from .names import light_norm, norm

# kind: item | date | quantity
# kw: {lang: [keywords]}; "*" applies to all languages (English cues, common on fil pages)
REL: dict[str, dict] = {}


def _r(pid, label, kind, kw, compare=False):
    REL[pid] = {"pid": pid, "label": label, "kind": kind, "compare": compare,
                "kw": {lg: [norm(k) for k in ks] for lg, ks in kw.items()}}


# ------------------------------------------------------------------ person -> item
_BIRTH = {"th": ["เกิด", "ถิ่นกำเนิด", "บ้านเกิด", "ประสูติ", "พระราชสมภพ", "ชาติภูมิ"],
          "id": ["lahir", "kelahiran", "dilahirkan"], "ms": ["lahir", "dilahirkan", "kelahiran", "diputerakan"],
          "vi": ["sinh", "chao doi", "que quan", "sinh ra"],
          "fil": ["ipinanganak", "isinilang", "pinanganak", "sinilang", "kapanganakan", "born"]}
_DEATH = {"th": ["เสียชีวิต", "ถึงแก่", "สิ้นพระชนม์", "สวรรคต", "อนิจกรรม", "ถึงแก่กรรม", "มรณภาพ", "สิ้นชีวิต", "ตาย"],
          "id": ["meninggal", "wafat", "tewas", "gugur", "mangkat", "kematian"],
          "ms": ["meninggal", "wafat", "mangkat", "kembali ke rahmatullah", "kematian", "terkorban"],
          "vi": ["mat", "qua doi", "tu tran", "hy sinh", "tu tran", "bang ha", "tu the", "qua doi"],
          "fil": ["namatay", "yumao", "pumanaw", "died", "kamatayan", "binawian"]}
_PARENT = {"th": ["บิดา", "พ่อ", "มารดา", "แม่", "บุตร", "ธิดา", "ลูก", "พระราชบิดา", "พระราชมารดา", "พระราชโอรส",
                  "พระราชธิดา", "พระโอรส", "พระธิดา", "พระบิดา", "พระมารดา"],
           "id": ["ayah", "bapak", "ibu", "putra", "putri", "anak", "ayahanda", "ibunda", "orang tua"],
           "ms": ["bapa", "ayah", "ibu", "anak", "putera", "puteri", "bonda", "ayahanda", "ibu bapa"],
           "vi": ["cha", "bo", "me", "con trai", "con gai", "than phu", "than mau", "con"],
           "fil": ["ama", "ina", "anak", "tatay", "nanay", "magulang", "father", "mother"]}
_r("P19", "place of birth", "item", _BIRTH)
_r("P20", "place of death", "item", _DEATH)
_r("P22", "father", "item", _PARENT)
_r("P25", "mother", "item", _PARENT)
_r("P26", "spouse", "item", {
    "th": ["สมรส", "ภรรยา", "สามี", "แต่งงาน", "คู่สมรส", "พระมเหสี", "พระสวามี", "ภริยา", "เสกสมรส"],
    "id": ["menikah", "istri", "suami", "pernikahan", "nikah", "isteri", "pasangan"],
    "ms": ["berkahwin", "isteri", "suami", "perkahwinan", "nikah", "pasangan", "bernikah"],
    "vi": ["ket hon", "vo", "chong", "ket duyen", "phu nhan"],
    "fil": ["asawa", "ikinasal", "napangasawa", "kabiyak", "married"]})
_r("P69", "educated at", "item", {
    "th": ["ศึกษา", "จบ", "สำเร็จการศึกษา", "เรียน", "ปริญญา", "ศิษย์เก่า"],
    "id": ["pendidikan", "belajar", "lulus", "kuliah", "studi", "bersekolah", "menempuh", "alumni", "lulusan"],
    "ms": ["pendidikan", "belajar", "lulus", "menuntut", "ijazah", "graduan", "melanjutkan", "bersekolah", "lulusan"],
    "vi": ["hoc", "tot nghiep", "theo hoc", "sinh vien", "cu nhan"],
    "fil": ["nag-aral", "nagtapos", "pag-aaral", "nag aral", "edukasyon", "studied", "graduated", "kolehiyo"]})
_r("P102", "member of political party", "item", {
    "th": ["พรรค", "สมาชิก"], "id": ["partai", "anggota", "kader"], "ms": ["parti", "ahli", "anggota"],
    "vi": ["dang", "dang vien"], "fil": ["partido", "kasapi", "miyembro", "party"]})
_r("P264", "record label", "item", {
    "th": ["ค่าย", "สังกัด", "ค่ายเพลง"], "id": ["label", "rekaman", "perusahaan rekaman", "bernaung"],
    "ms": ["label", "rakaman", "syarikat rakaman", "bernaung"], "vi": ["hang dia", "cong ty", "hang thu am"],
    "fil": ["label", "record", "kompanya"]})
_r("P108", "employer", "item", {
    "th": ["ทำงาน", "รับราชการ", "ประจำ", "สังกัด", "อาจารย์"], "id": ["bekerja", "bertugas", "mengajar", "karyawan", "pegawai"],
    "ms": ["bekerja", "berkhidmat", "mengajar", "pensyarah", "kakitangan"], "vi": ["lam viec", "cong tac", "giang day", "giang vien"],
    "fil": ["nagtrabaho", "nagturo", "naglingkod", "empleyado", "worked"]})

# ------------------------------------------------------------------ work -> item
_AUTH = {"th": ["ประพันธ์", "เขียน", "ผู้แต่ง", "แต่ง", "นักเขียน", "บทประพันธ์", "ผลงาน"],
         "id": ["karya", "ditulis", "penulis", "karangan", "dikarang", "pengarang"],
         "ms": ["karya", "ditulis", "penulis", "karangan", "dikarang", "nukilan", "pengarang"],
         "vi": ["tac gia", "viet", "sang tac", "but danh"],
         "fil": ["isinulat", "akda", "sinulat", "may-akda", "manunulat", "may akda", "written", "author"]}
_r("P50", "author", "item", _AUTH)
_r("P57", "director", "item", {
    "th": ["กำกับ", "ผู้กำกับ"], "id": ["disutradarai", "sutradara", "arahan", "garapan"],
    "ms": ["arahan", "diarahkan", "pengarah"], "vi": ["dao dien"],
    "fil": ["direktor", "idinirek", "direksiyon", "direksyon", "directed", "director"]})
_r("P58", "screenwriter", "item", {
    "th": ["บทภาพยนตร์", "เขียนบท", "บทโดย", "บทละคร"], "id": ["skenario", "penulis skenario", "naskah", "ditulis"],
    "ms": ["lakon layar", "skrip", "ditulis", "penulis skrip"], "vi": ["kich ban", "bien kich"],
    "fil": ["iskrip", "isinulat", "sumulat", "screenplay", "written"]})
_r("P86", "composer", "item", {
    "th": ["ประพันธ์", "แต่ง", "ทำนอง", "ดนตรีโดย", "เรียบเรียง", "ผู้ประพันธ์"],
    "id": ["diciptakan", "ciptaan", "komposer", "digubah", "pencipta", "gubahan"],
    "ms": ["gubahan", "ciptaan", "digubah", "komposer", "dicipta", "pencipta", "penggubah"],
    "vi": ["sang tac", "nhac si", "soan", "pho nhac"],
    "fil": ["kompositor", "nilikha", "kinatha", "isinulat", "composed", "composer"]})
_r("P162", "producer", "item", {
    "th": ["อำนวยการสร้าง", "ผู้สร้าง", "โปรดิวเซอร์", "ผลิต", "ผู้จัด"], "id": ["produser", "diproduksi", "produksi"],
    "ms": ["penerbit", "diterbitkan", "terbitan", "produser"], "vi": ["san xuat", "nha san xuat"],
    "fil": ["prodyuser", "ginawa", "producer", "produced"]})
_r("P170", "creator", "item", {
    "th": ["สร้าง", "ผู้สร้าง", "ผลงาน", "สร้างสรรค์"], "id": ["dibuat", "pencipta", "diciptakan", "karya", "pembuat"],
    "ms": ["dicipta", "pencipta", "karya", "dihasilkan"], "vi": ["tao ra", "sang tao", "tac gia", "sang tac"],
    "fil": ["lumikha", "ginawa", "nilikha", "created", "creator"]})
_r("P175", "performer", "item", {
    "th": ["ร้อง", "ขับร้อง", "นักร้อง", "ศิลปิน", "แสดง"],
    "id": ["dinyanyikan", "penyanyi", "dibawakan", "membawakan", "dipopulerkan"],
    "ms": ["nyanyian", "dinyanyikan", "penyanyi", "dipersembahkan", "dendangan"],
    "vi": ["trinh bay", "the hien", "ca si", "hat"],
    "fil": ["inawit", "mang-aawit", "kinanta", "awitin", "performed", "singer"]})
_r("P272", "production company", "item", {
    "th": ["บริษัท", "ผลิต", "สร้างโดย", "ค่าย", "อำนวยการสร้าง"], "id": ["produksi", "rumah produksi", "diproduksi", "studio"],
    "ms": ["produksi", "terbitan", "syarikat", "diterbitkan", "studio"], "vi": ["san xuat", "hang phim", "cong ty"],
    "fil": ["produksyon", "ginawa ng", "prodyus", "production", "studio"]})
_r("P449", "original broadcaster", "item", {
    "th": ["ออกอากาศ", "ช่อง", "สถานี", "ทางช่อง"], "id": ["ditayangkan", "tayang", "stasiun", "disiarkan", "televisi"],
    "ms": ["disiarkan", "siaran", "saluran", "ditayangkan", "rangkaian"], "vi": ["phat song", "kenh", "trinh chieu", "dai truyen hinh"],
    "fil": ["ipinalabas", "isinahimpapawid", "network", "inere", "ipinapalabas", "aired", "himpilan"]})
_r("P144", "based on", "item", {
    "th": ["สร้างจาก", "ดัดแปลง", "อิงจาก", "จากนวนิยาย", "สร้างมาจาก", "นำมาสร้าง"],
    "id": ["berdasarkan", "diadaptasi", "adaptasi", "diangkat"], "ms": ["berdasarkan", "adaptasi", "diadaptasi", "diangkat"],
    "vi": ["dua tren", "chuyen the", "phong theo", "dua theo", "cai bien"],
    "fil": ["batay", "hango", "adaptasyon", "based", "adapted"]})
_r("P123", "publisher", "item", {
    "th": ["จัดพิมพ์", "สำนักพิมพ์", "ตีพิมพ์", "จัดจำหน่าย"], "id": ["penerbit", "diterbitkan", "terbitan"],
    "ms": ["penerbit", "diterbitkan", "terbitan"], "vi": ["nha xuat ban", "xuat ban", "phat hanh"],
    "fil": ["inilathala", "tagapaglathala", "nilimbag", "published", "publisher"]})
_r("P676", "lyrics by", "item", {
    "th": ["คำร้อง", "เนื้อร้อง", "ประพันธ์", "เนื้อเพลง"], "id": ["lirik", "ditulis", "syair"],
    "ms": ["lirik", "senikata", "seni kata", "ditulis"], "vi": ["loi", "loi bai hat"],
    "fil": ["liriko", "titik", "lyrics", "isinulat"]})
_r("P155", "follows", "item", {
    "th": ["ก่อนหน้า", "ต่อจาก", "ภาคก่อน", "ภาคแรก"], "id": ["sebelumnya", "pendahulu", "lanjutan", "sekuel"],
    "ms": ["sebelumnya", "sekuel", "lanjutan"], "vi": ["truoc do", "phan truoc", "tien than", "tiep noi"],
    "fil": ["nauna", "sinundan", "kasunod", "sequel", "preceded"]})
_r("P156", "followed by", "item", {
    "th": ["ภาคต่อ", "ถัดไป", "ตามมาด้วย", "ภาคที่"], "id": ["selanjutnya", "sekuel", "lanjutan", "berikutnya", "penerus"],
    "ms": ["seterusnya", "sekuel", "berikutnya", "lanjutan"], "vi": ["tiep theo", "phan tiep", "phan hai", "hau truyen"],
    "fil": ["kasunod", "sumunod", "sequel", "followed"]})

# ------------------------------------------------------------------ place / org -> item
_LOC = {"th": ["ตั้งอยู่", "อยู่ใน", "ตำบล", "อำเภอ", "จังหวัด", "เขต", "แขวง", "ที่ตั้ง"],
        "id": ["terletak", "berada", "kecamatan", "kabupaten", "provinsi", "kota", "desa", "wilayah", "lokasi", "kelurahan"],
        "ms": ["terletak", "berada", "daerah", "negeri", "mukim", "bandar", "lokasi", "kampung"],
        "vi": ["thuoc", "nam o", "nam tai", "tinh", "huyen", "xa", "phuong", "thi xa", "quan", "dia chi"],
        "fil": ["matatagpuan", "nasa", "lalawigan", "bayan", "lungsod", "munisipalidad", "rehiyon", "barangay", "located"]}
_r("P131", "located in the administrative territorial entity", "item", _LOC)
_r("P276", "location", "item", {
    "th": ["ตั้งอยู่", "จัดขึ้น", "เกิดขึ้น", "ที่ตั้ง", "สถานที่", "ณ"],
    "id": ["berlangsung", "diadakan", "terjadi", "terletak", "digelar", "lokasi", "bertempat"],
    "ms": ["berlangsung", "diadakan", "berlaku", "terletak", "lokasi", "bertempat"],
    "vi": ["dien ra", "to chuc", "xay ra", "nam o", "dia diem", "tai"],
    "fil": ["ginanap", "naganap", "idinaos", "matatagpuan", "lokasyon", "held"]})
_r("P159", "headquarters location", "item", {
    "th": ["สำนักงานใหญ่", "ที่ตั้ง", "ตั้งอยู่", "สำนักงาน", "ที่ทำการ"],
    "id": ["kantor pusat", "berkantor", "bermarkas", "markas", "berpusat", "terletak", "berkedudukan"],
    "ms": ["ibu pejabat", "beribu pejabat", "berpusat", "terletak", "berpangkalan", "berpejabat"],
    "vi": ["tru so", "dat tai", "co so", "dat tru so"],
    "fil": ["punong tanggapan", "punong himpilan", "nakabase", "matatagpuan", "headquarters", "headquartered", "tanggapan"]})
_r("P112", "founded by", "item", {
    "th": ["ก่อตั้ง", "ผู้ก่อตั้ง", "สถาปนา", "ทรงสร้าง", "ทรงก่อตั้ง", "จัดตั้ง"],
    "id": ["didirikan", "pendiri", "mendirikan", "dibentuk", "membentuk", "dirintis"],
    "ms": ["diasaskan", "pengasas", "ditubuhkan", "mengasaskan", "menubuhkan"],
    "vi": ["thanh lap", "sang lap", "nguoi sang lap", "xay dung", "dung", "khai sang"],
    "fil": ["itinatag", "nagtatag", "tagapagtatag", "itinayo", "founded", "founder"]})
_r("P36", "capital", "item", {
    "th": ["เมืองหลวง", "เมืองเอก", "ศูนย์กลาง", "ศาลากลาง", "ที่ว่าการ"],
    "id": ["ibu kota", "ibukota", "pusat pemerintahan"], "ms": ["ibu negeri", "ibu kota", "pusat pentadbiran", "bandar diraja", "pusat"],
    "vi": ["thu do", "thu phu", "ly so", "tinh ly", "huyen ly", "trung tam hanh chinh", "tinh ly"],
    "fil": ["kabisera", "punong lungsod", "sentro", "kapital", "punong bayan", "capital"]})
_r("P206", "located in or next to body of water", "item", {
    "th": ["แม่น้ำ", "ริม", "ทะเล", "ชายฝั่ง", "อ่าว", "ทะเลสาบ", "ติด", "ลุ่มน้ำ"],
    "id": ["sungai", "tepi", "pantai", "laut", "danau", "selat", "teluk", "muara", "pesisir"],
    "ms": ["sungai", "tebing", "pantai", "laut", "tasik", "selat", "teluk", "muara", "persisiran"],
    "vi": ["song", "ven", "bo", "bien", "ho", "vinh"],
    "fil": ["ilog", "baybayin", "dagat", "lawa", "look", "tabi", "river", "bay"]})
_r("P749", "parent organization", "item", {
    "th": ["บริษัทแม่", "ในเครือ", "บริษัทลูก", "สังกัด", "เป็นส่วนหนึ่ง", "ภายใต้", "บริษัทย่อย", "หน่วยงาน"],
    "id": ["anak perusahaan", "induk", "bagian dari", "milik", "dimiliki", "di bawah", "naungan", "unit"],
    "ms": ["anak syarikat", "induk", "sebahagian", "milik", "dimiliki", "di bawah", "naungan"],
    "vi": ["cong ty con", "cong ty me", "truc thuoc", "thuoc", "so huu", "don vi"],
    "fil": ["subsidiary", "sangay", "pag-aari", "bahagi", "sa ilalim", "parent"]})
_r("P127", "owned by", "item", {
    "th": ["เจ้าของ", "เป็นของ", "ถือหุ้น", "ในเครือ"], "id": ["milik", "dimiliki", "pemilik", "kepemilikan"],
    "ms": ["milik", "dimiliki", "pemilik", "pemilikan"], "vi": ["so huu", "chu so huu", "thuoc"],
    "fil": ["may-ari", "pag-aari", "pagmamay-ari", "owned", "owner"]})
_r("P137", "operator", "item", {
    "th": ["ดำเนินการ", "บริหาร", "ให้บริการ", "ดูแล", "ควบคุม"], "id": ["dikelola", "dioperasikan", "pengelola", "operator"],
    "ms": ["dikendalikan", "diuruskan", "pengendali", "dikelola", "diselenggara"], "vi": ["van hanh", "quan ly", "khai thac"],
    "fil": ["pinapatakbo", "pinamamahalaan", "operator", "operated", "pinangangasiwaan"]})
_r("P138", "named after", "item", {
    "th": ["ตั้งชื่อ", "ชื่อตาม", "ตามชื่อ", "เพื่อเป็นเกียรติ", "พระราชทานนาม", "มาจากชื่อ", "ตามพระนาม"],
    "id": ["dinamai", "dinamakan", "diambil dari nama", "menghormati", "diabadikan"],
    "ms": ["dinamakan", "sempena", "mengambil nama"],
    "vi": ["dat ten", "mang ten", "theo ten"],
    "fil": ["ipinangalan", "isinunod", "hinango ang pangalan", "bilang parangal", "named"]})
_r("P361", "part of", "item", {
    "th": ["ส่วนหนึ่ง", "หนึ่งใน", "ภาค", "ชุด"], "id": ["bagian", "salah satu", "termasuk"],
    "ms": ["sebahagian", "salah satu", "termasuk"], "vi": ["mot phan", "thuoc", "mot trong", "nam trong"],
    "fil": ["bahagi", "kabilang", "isa sa", "part"]})
_r("P740", "location of formation", "item", {
    "th": ["ก่อตั้ง", "ก่อตั้งขึ้น", "รวมตัว"], "id": ["dibentuk", "didirikan", "terbentuk", "berdiri", "asal"],
    "ms": ["ditubuhkan", "dibentuk", "diasaskan", "berasal"], "vi": ["thanh lap", "hinh thanh", "xuat than"],
    "fil": ["itinatag", "nabuo", "binuo", "formed"]})
_r("P115", "home venue", "item", {
    "th": ["สนาม", "สนามเหย้า", "ใช้สนาม"], "id": ["stadion", "kandang", "markas", "bermarkas", "homebase"],
    "ms": ["stadium", "gelanggang", "laman", "padang"], "vi": ["san", "san nha", "thi dau"],
    "fil": ["istadyum", "palaruan", "home", "arena"]})
_r("P664", "organizer", "item", {
    "th": ["จัด", "จัดโดย", "ผู้จัด", "เจ้าภาพ", "จัดขึ้น"], "id": ["diselenggarakan", "penyelenggara", "diadakan", "digelar"],
    "ms": ["dianjurkan", "penganjur", "anjuran"], "vi": ["to chuc", "ban to chuc", "dang cai"],
    "fil": ["inorganisa", "tagapag-organisa", "itinaguyod", "organized"]})
_r("P1346", "winner", "item", {
    "th": ["ชนะ", "ชนะเลิศ", "แชมป์", "คว้า", "ผู้ชนะ"], "id": ["menang", "pemenang", "juara", "memenangkan", "memenangi"],
    "ms": ["menang", "pemenang", "juara", "memenangi", "johan"], "vi": ["vo dich", "chien thang", "gianh", "thang", "dang quang"],
    "fil": ["nanalo", "nagwagi", "kampeon", "panalo", "wagi", "won", "winner"]})
_r("P885", "origin of the watercourse", "item", {
    "th": ["ต้นน้ำ", "ไหล", "ต้นกำเนิด", "เกิดจาก"], "id": ["hulu", "mengalir", "mata air", "berhulu", "bersumber"],
    "ms": ["hulu", "mengalir", "punca", "berpunca"], "vi": ["bat nguon", "nguon", "chay"],
    "fil": ["nagmula", "dumadaloy", "pinagmulan", "source"]})
_r("P403", "mouth of the watercourse", "item", {
    "th": ["ไหลลง", "ปากแม่น้ำ", "ไหลออก", "บรรจบ"], "id": ["bermuara", "muara", "mengalir"], "ms": ["bermuara", "kuala", "muara", "mengalir"],
    "vi": ["do ra", "cua song", "chay ra", "do vao"], "fil": ["bunganga", "wawa", "dumadaloy", "mouth"]})
_r("P610", "highest point", "item", {
    "th": ["จุดสูงสุด", "ยอด", "ยอดเขา"], "id": ["puncak", "titik tertinggi"], "ms": ["puncak", "tertinggi"],
    "vi": ["dinh", "cao nhat"], "fil": ["tuktok", "pinakamataas", "highest"]})
_r("P84", "architect", "item", {
    "th": ["สถาปนิก", "ออกแบบ"], "id": ["arsitek", "dirancang", "perancang"], "ms": ["arkitek", "direka", "pereka"],
    "vi": ["kien truc su", "thiet ke"], "fil": ["arkitekto", "dinisenyo", "architect", "designed"]})
_r("P149", "architectural style", "item", {
    "th": ["ศิลปะ", "สถาปัตยกรรม", "แบบ", "ศิลปกรรม"], "id": ["arsitektur", "gaya"], "ms": ["seni bina", "gaya"],
    "vi": ["kien truc", "phong cach"], "fil": ["arkitektura", "estilo", "style"]})
_r("P2341", "indigenous to", "item", {
    "th": ["พื้นเมือง", "ท้องถิ่น", "ดั้งเดิม", "ต้นกำเนิด"], "id": ["asli", "khas", "tradisional", "berasal dari"],
    "ms": ["asli", "tradisional", "berasal dari", "khas"], "vi": ["truyen thong", "dac san", "co nguon goc", "ban dia"],
    "fil": ["katutubo", "tradisyonal", "nagmula", "native"]})
_r("P61", "discoverer or inventor", "item", {
    "th": ["คิดค้น", "ประดิษฐ์", "ค้นพบ", "ผู้คิดค้น"], "id": ["ditemukan", "penemu", "diciptakan", "menemukan"],
    "ms": ["dicipta", "pencipta", "ditemui", "penemu"], "vi": ["phat minh", "sang che", "phat hien", "tim ra"],
    "fil": ["inimbento", "natuklasan", "imbentor", "invented", "nilikha"]})

# ------------------------------------------------------------------ dates
_START = {"th": ["ก่อตั้ง", "สร้าง", "สถาปนา", "จัดตั้ง", "เปิด", "ตั้งขึ้น", "เริ่ม", "ก่อสร้าง", "ยกฐานะ"],
          "id": ["didirikan", "berdiri", "dibentuk", "dibangun", "diresmikan", "dibuka", "sejak", "pendirian", "terbentuk"],
          "ms": ["ditubuhkan", "diasaskan", "dibina", "dirasmikan", "dibuka", "sejak", "penubuhan", "dibentuk"],
          "vi": ["thanh lap", "xay dung", "khanh thanh", "ra doi", "hinh thanh", "khoi cong", "dung", "thanh lap ngay"],
          "fil": ["itinatag", "itinayo", "binuksan", "nabuo", "sinimulan", "founded", "established", "pagkakatatag"]}
_r("P569", "date of birth", "date", _BIRTH, compare=True)
_r("P570", "date of death", "date", _DEATH, compare=True)
_r("P571", "inception", "date", _START, compare=True)
_r("P576", "dissolved, abolished or demolished date", "date", {
    "th": ["ยุบ", "ยกเลิก", "สิ้นสุด", "ปิด", "รื้อ"], "id": ["dibubarkan", "bubar", "ditutup", "berakhir", "dihapus"],
    "ms": ["dibubarkan", "bubar", "ditutup", "berakhir", "dimansuhkan"], "vi": ["giai the", "giai tan", "cham dut", "dong cua", "bai bo"],
    "fil": ["binuwag", "isinara", "nagwakas", "dissolved", "inalis"]}, compare=True)
_r("P577", "publication date", "date", {
    "th": ["ออกอากาศ", "ฉาย", "เผยแพร่", "ตีพิมพ์", "วางจำหน่าย", "ออกฉาย", "ปล่อย", "จำหน่าย", "เข้าฉาย"],
    "id": ["dirilis", "diterbitkan", "tayang", "ditayangkan", "rilis", "terbit", "diluncurkan", "dipublikasikan"],
    "ms": ["dikeluarkan", "diterbitkan", "ditayangkan", "keluaran", "tayangan", "dilancarkan", "diterbit"],
    "vi": ["phat hanh", "ra mat", "cong chieu", "xuat ban", "khoi chieu", "trinh chieu", "phat song"],
    "fil": ["inilabas", "ipinalabas", "inilathala", "nailathala", "released", "published", "inilunsad"]}, compare=True)
_r("P580", "start time", "date", {
    "th": ["เริ่ม", "เกิดขึ้น", "จัดขึ้น", "เมื่อ", "ปะทุ"], "id": ["dimulai", "terjadi", "berlangsung", "dimulainya", "pecah"],
    "ms": ["bermula", "berlaku", "berlangsung", "dimulakan", "tercetus"], "vi": ["bat dau", "dien ra", "xay ra", "no ra"],
    "fil": ["nagsimula", "naganap", "ginanap", "sumiklab", "began", "started"]}, compare=True)
_r("P582", "end time", "date", {
    "th": ["สิ้นสุด", "จบ", "ยุติ"], "id": ["berakhir", "selesai", "usai"], "ms": ["berakhir", "tamat", "selesai"],
    "vi": ["ket thuc", "cham dut"], "fil": ["natapos", "nagwakas", "ended"]}, compare=False)
_r("P585", "point in time", "date", {
    "th": ["เกิดขึ้น", "จัดขึ้น", "เมื่อ", "วันที่"], "id": ["terjadi", "berlangsung", "diadakan", "digelar", "pada"],
    "ms": ["berlaku", "berlangsung", "diadakan", "pada"], "vi": ["xay ra", "dien ra", "to chuc", "vao ngay"],
    "fil": ["naganap", "ginanap", "idinaos", "noong", "occurred", "held"]}, compare=True)
_r("P1619", "date of official opening", "date", {
    "th": ["เปิด", "เปิดใช้", "เปิดให้บริการ", "เปิดอย่างเป็นทางการ"], "id": ["dibuka", "diresmikan", "beroperasi", "peresmian"],
    "ms": ["dibuka", "dirasmikan", "beroperasi", "perasmian"], "vi": ["khanh thanh", "mo cua", "khai truong", "dua vao su dung", "khai thac"],
    "fil": ["binuksan", "pinasinayaan", "opened", "inagurasyon"]}, compare=True)
_r("P575", "time of discovery or invention", "date", {
    "th": ["คิดค้น", "ประดิษฐ์", "ค้นพบ"], "id": ["ditemukan", "diciptakan", "penemuan"], "ms": ["dicipta", "ditemui", "penemuan"],
    "vi": ["phat minh", "phat hien", "sang che"], "fil": ["natuklasan", "inimbento", "discovered", "invented"]}, compare=True)

# ------------------------------------------------------------------ quantities
_r("P2044", "elevation above sea level", "quantity", {
    "th": ["ความสูง", "สูง", "ระดับน้ำทะเล"], "id": ["ketinggian", "tinggi", "permukaan laut", "mdpl"],
    "ms": ["ketinggian", "tinggi", "aras laut", "paras laut"], "vi": ["do cao", "cao", "muc nuoc bien"],
    "fil": ["taas", "elebasyon", "kataasan", "elevation", "metro"]}, compare=True)
_r("P2046", "area", "quantity", {
    "th": ["พื้นที่", "ตารางกิโลเมตร", "ไร่", "เนื้อที่"], "id": ["luas", "km2", "hektare", "kilometer persegi"],
    "ms": ["keluasan", "luas", "km2", "hektar", "kilometer persegi"], "vi": ["dien tich", "km2", "ha"],
    "fil": ["lawak", "sukat", "kilometro kuwadrado", "km2", "area"]}, compare=True)
_r("P2043", "length", "quantity", {
    "th": ["ความยาว", "ยาว"], "id": ["panjang", "sepanjang"], "ms": ["panjang", "sepanjang"],
    "vi": ["chieu dai", "dai"], "fil": ["haba", "length", "kilometro"]}, compare=True)
_r("P2048", "height", "quantity", {
    "th": ["ความสูง", "สูง"], "id": ["tinggi", "ketinggian"], "ms": ["tinggi", "ketinggian"],
    "vi": ["chieu cao", "cao"], "fil": ["taas", "height", "metro"]}, compare=True)
_r("P1082", "population", "quantity", {
    "th": ["ประชากร", "จำนวนประชากร"], "id": ["penduduk", "populasi", "jiwa"], "ms": ["penduduk", "populasi"],
    "vi": ["dan so", "dan"], "fil": ["populasyon", "katao", "population"]}, compare=True)
_r("P1120", "number of deaths", "quantity", {
    "th": ["เสียชีวิต", "ตาย", "ผู้เสียชีวิต"], "id": ["tewas", "meninggal", "korban jiwa", "korban"],
    "ms": ["terkorban", "maut", "meninggal", "korban"], "vi": ["thiet mang", "chet", "tu vong", "nan nhan"],
    "fil": ["namatay", "nasawi", "patay", "killed", "died"]}, compare=True)
_r("P1083", "maximum capacity", "quantity", {
    "th": ["ความจุ", "จุ", "ที่นั่ง"], "id": ["kapasitas", "menampung", "tempat duduk"],
    "ms": ["kapasiti", "muatan", "menampung", "tempat duduk"], "vi": ["suc chua", "cho ngoi"],
    "fil": ["kapasidad", "upuan", "kayang", "capacity"]}, compare=True)
_r("P1101", "floors above ground", "quantity", {
    "th": ["ชั้น"], "id": ["lantai"], "ms": ["tingkat"], "vi": ["tang"], "fil": ["palapag", "floors", "storey"]}, compare=True)
_r("P2047", "duration", "quantity", {
    "th": ["นาที", "ความยาว"], "id": ["menit", "durasi"], "ms": ["minit", "durasi", "tempoh"],
    "vi": ["phut", "thoi luong"], "fil": ["minuto", "haba", "minutes"]}, compare=True)
_r("P1128", "employees", "quantity", {
    "th": ["พนักงาน"], "id": ["karyawan", "pegawai"], "ms": ["pekerja", "kakitangan"], "vi": ["nhan vien"],
    "fil": ["empleyado", "manggagawa", "employees"]}, compare=True)

# ------------------------------------------------------------------ Vietnamese keywords with diacritics
# Stripping Vietnamese diacritics makes keywords collide ("nằm trong" vs "miền Nam trong"), so
# Vietnamese keywords are matched on `light_norm` text (case-folded, diacritics kept).
VI_KW = {'P19': ['sinh', 'chào đời', 'quê quán', 'sinh ra'], 'P20': ['mất', 'qua đời', 'từ trần', 'hy sinh', 'băng hà', 'tạ thế'], 'P22': ['cha', 'bố', 'mẹ', 'con trai', 'con gái', 'thân phụ', 'thân mẫu', 'con'], 'P25': ['cha', 'bố', 'mẹ', 'con trai', 'con gái', 'thân phụ', 'thân mẫu', 'con'], 'P26': ['kết hôn', 'vợ', 'chồng', 'kết duyên', 'phu nhân'], 'P69': ['học', 'tốt nghiệp', 'theo học', 'sinh viên', 'cử nhân'], 'P102': ['đảng viên', 'gia nhập đảng', 'thành viên'], 'P264': ['hãng đĩa', 'công ty', 'hãng thu âm'], 'P108': ['làm việc', 'công tác', 'giảng dạy', 'giảng viên'], 'P50': ['tác giả', 'viết', 'sáng tác', 'bút danh'], 'P57': ['đạo diễn'], 'P58': ['kịch bản', 'biên kịch'], 'P86': ['sáng tác', 'nhạc sĩ', 'soạn', 'phổ nhạc'], 'P162': ['sản xuất', 'nhà sản xuất'], 'P170': ['tạo ra', 'sáng tạo', 'tác giả', 'sáng tác'], 'P175': ['trình bày', 'thể hiện', 'ca sĩ', 'hát'], 'P272': ['sản xuất', 'hãng phim', 'công ty'], 'P449': ['phát sóng', 'kênh', 'trình chiếu', 'đài truyền hình'], 'P144': ['dựa trên', 'chuyển thể', 'phỏng theo', 'dựa theo', 'cải biên'], 'P123': ['nhà xuất bản', 'xuất bản', 'phát hành'], 'P676': ['lời bài hát', 'lời', 'viết lời'], 'P155': ['trước đó', 'phần trước', 'tiền thân', 'tiếp nối'], 'P156': ['tiếp theo', 'phần tiếp', 'phần hai', 'hậu truyện'], 'P131': ['thuộc', 'nằm ở', 'nằm tại', 'tỉnh', 'huyện', 'xã', 'phường', 'thị xã', 'quận', 'địa chỉ'], 'P276': ['diễn ra', 'tổ chức', 'xảy ra', 'nằm ở', 'địa điểm'], 'P159': ['trụ sở', 'đặt tại', 'đặt trụ sở'], 'P112': ['thành lập', 'sáng lập', 'người sáng lập', 'xây dựng', 'khai sáng'], 'P36': ['thủ đô', 'thủ phủ', 'lỵ sở', 'tỉnh lỵ', 'huyện lỵ', 'trung tâm hành chính'], 'P206': ['sông', 'ven', 'bờ', 'biển', 'hồ', 'vịnh'], 'P749': ['công ty con', 'công ty mẹ', 'trực thuộc', 'thuộc', 'sở hữu', 'đơn vị'], 'P127': ['sở hữu', 'chủ sở hữu', 'thuộc'], 'P137': ['vận hành', 'quản lý', 'khai thác'], 'P138': ['đặt tên', 'mang tên', 'theo tên'], 'P361': ['một phần', 'thuộc', 'một trong', 'nằm trong'], 'P740': ['thành lập', 'hình thành', 'xuất thân'], 'P115': ['sân nhà', 'sân vận động', 'thi đấu'], 'P664': ['tổ chức', 'ban tổ chức', 'đăng cai'], 'P1346': ['vô địch', 'chiến thắng', 'giành', 'thắng', 'đăng quang'], 'P885': ['bắt nguồn', 'nguồn', 'chảy'], 'P403': ['đổ ra', 'cửa sông', 'chảy ra', 'đổ vào'], 'P610': ['đỉnh', 'cao nhất'], 'P84': ['kiến trúc sư', 'thiết kế'], 'P149': ['kiến trúc', 'phong cách'], 'P2341': ['truyền thống', 'đặc sản', 'có nguồn gốc', 'bản địa'], 'P61': ['phát minh', 'sáng chế', 'phát hiện', 'tìm ra'], 'P571': ['thành lập', 'xây dựng', 'khánh thành', 'ra đời', 'hình thành', 'khởi công'], 'P576': ['giải thể', 'giải tán', 'chấm dứt', 'đóng cửa', 'bãi bỏ'], 'P577': ['phát hành', 'ra mắt', 'công chiếu', 'xuất bản', 'khởi chiếu', 'trình chiếu', 'phát sóng'], 'P580': ['bắt đầu', 'diễn ra', 'xảy ra', 'nổ ra'], 'P582': ['kết thúc', 'chấm dứt'], 'P585': ['xảy ra', 'diễn ra', 'tổ chức', 'vào ngày'], 'P1619': ['khánh thành', 'mở cửa', 'khai trương', 'đưa vào sử dụng', 'khai thác'], 'P575': ['phát minh', 'phát hiện', 'sáng chế'], 'P2044': ['độ cao', 'cao', 'mực nước biển'], 'P2046': ['diện tích', 'km2'], 'P2043': ['chiều dài', 'dài'], 'P2048': ['chiều cao', 'cao'], 'P1082': ['dân số'], 'P1120': ['thiệt mạng', 'chết', 'tử vong', 'nạn nhân'], 'P1083': ['sức chứa', 'chỗ ngồi'], 'P1101': ['tầng'], 'P2047': ['phút', 'thời lượng'], 'P1128': ['nhân viên']}
VI_KW["P569"], VI_KW["P570"] = VI_KW["P19"], VI_KW["P20"]
for _pid, _kws in VI_KW.items():
    REL[_pid]["kw"]["vi"] = [light_norm(k) for k in _kws]


# ------------------------------------------------------------------ sets used by the pipeline
HOP_PIDS = [p for p, r in REL.items() if r["kind"] == "item"]
DATE_PIDS = [p for p, r in REL.items() if r["kind"] == "date"]
QTY_PIDS = [p for p, r in REL.items() if r["kind"] == "quantity"]
COMPARE_PIDS = [p for p, r in REL.items() if r["compare"]]
# Properties that also qualify as a hop to a *literal* answer at the end of a bridge/chain.
LITERAL_PIDS = DATE_PIDS + QTY_PIDS
# Structural properties fetched for every entity (types, country, native names).
STRUCT_PIDS = ["P31", "P279", "P17", "P27", "P495", "P1559", "P1705", "P1448", "P1477", "P1813", "P742", "P1449"]
NATIVE_NAME_PIDS = ["P1559", "P1705", "P1448", "P1477", "P1813", "P742", "P1449"]
ALL_PIDS = sorted(set(STRUCT_PIDS + list(REL)))

# Units of quantities (Wikidata QID -> English label) for the `unit` field.
UNITS = {"Q11573": "metre", "Q828224": "kilometre", "Q712226": "square kilometre", "Q35852": "hectare",
         "Q25343": "square metre", "Q7727": "minute", "Q11574": "second", "Q199": "1", "Q174728": "centimetre",
         "Q3710": "foot", "Q81292": "acre", "Q232291": "square mile", "Q253276": "mile"}


def kw_norm(text: str, lang: str) -> str:
    """Normalisation that keywords of `lang` are matched against."""
    return light_norm(text) if lang == "vi" else norm(text)


def keywords(pid: str, lang: str) -> list[str]:
    r = REL.get(pid)
    if not r:
        return []
    return r["kw"].get(lang, []) + r["kw"].get("*", [])
