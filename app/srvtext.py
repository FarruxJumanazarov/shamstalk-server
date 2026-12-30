"""Console texts of shamstalk-server in three languages. The English text is the key; the log stays English."""
LANG = "en"
LANGS = [("en", "English"), ("uz", "O'zbekcha"), ("ru", "Русский")]

UZ = {
    'Allowed music folders': 'Ruxsat etilgan musiqa papkalari',
    'Playing server folders is off on this server (music_paths = no)': "Bu serverda papkadan qo'yish o'chiq (music_paths = no)",
    'Music folders (the room computer: u+ path, u- path):': "Musiqa papkalari (xona kompyuterida: u+ yo'l, u- yo'l):",
    'The installer of version %s was started.': "%s versiyaning o'rnatgichi ishga tushirildi.",
    'Server setup': 'Serverni sozlash',
    'UDP port (0: the same as the port)': 'UDP port (0: port bilan bir xil)',
    '&Find my outside address': 'Tashqi manzilni &aniqlash',
    'First administrator login (empty: register later with the admin code)': "Birinchi administrator logini (bo'sh: keyin admin kodi bilan ro'yxatdan o'tiladi)",
    '&Save': '&Saqlash',
    '&Cancel': '&Bekor qilish',
    'Room computer tokens': 'Xona kompyuteri tokenlari',
    'Status:': 'Holat:',
    'Address and port:': 'Manzil va port:',
    'Link:': 'Havola:',
    '&Copy the link': 'Havolani &nusxalash',
    'Admin code:': 'Admin kodi:',
    'New &admin code': 'Yangi &admin kodi',
    'Log:': 'Jurnal:',
    '&Stop': "&To'xtatish",
    '&Start': '&Ishga tushirish',
    'S&etup...': '&Sozlash...',
    '&Tokens...': 'T&okenlar...',
    '&Backup...': '&Zaxira...',
    'Check the &port': '&Portni tekshirish',
    'Start the server when I sign in to &Windows': "&Windows'ga kirganimda server ham ishga tushsin",
    'Restart the server now?': 'Server hozir qayta ishga tushirilsinmi?',
    'The window closes, the server keeps running. Open the window again to stop it.': "Oyna yopiladi, server ishlashda davom etadi. To'xtatish uchun oynani qayta oching.",
    "Language / Til / Язык": "Language / Til / Язык",
    "Shams Talk server setup. Press Enter to take the answer in brackets.":
        "Shams Talk serverini sozlash. Qavs ichidagi javobni olish uchun Enter bosing.",
    "Server name": "Server nomi",
    "Main room name": "Asosiy xona nomi",
    'A new server version is available': 'Serverning yangi versiyasi bor',
    'Update: sudo shamstalk-server update': 'Yangilash: sudo shamstalk-server update',
    'Update: the Updates button in the server window': 'Yangilash: server oynasidagi Yangilanishlar tugmasi',
    '&Updates...': '&Yangilanishlar...',
    'Version %s is ready. Install it now? The server stops for a moment.': "%s versiya tayyor. Hozir o'rnatilsinmi? Server bir lahzaga to'xtaydi.",
    'The update could not be checked': "Yangilanishni tekshirib bo'lmadi",
    "This processor has no SSE4.2 or POPCNT: NumPy 2.3 is used (newer NumPy needs them).": "Bu protsessorda SSE4.2 yoki POPCNT yo'q: NumPy 2.3 qo'yiladi (yangi NumPy ularni talab qiladi).",
    "The room name must be 2-40 characters": "Xona nomi 2-40 belgi bo'lsin",
    "Main room name:": "Asosiy xona nomi:",
    "Port (TCP and UDP)": "Port (TCP va UDP)",
    "A separate UDP port?": "UDP uchun alohida port kerakmi?",
    "UDP port": "UDP port",
    "Address people will type (domain or outside IP)": "Odamlar yozadigan manzil (domen yoki tashqi IP)",
    "Finding the outside address...": "Tashqi manzil aniqlanmoqda...",
    "How many people at most": "Ko'pi bilan nechta odam",
    "May guests come in without an account?": "Mehmonlar hisobsiz kira oladimi?",
    "First administrator login (Enter: none, register later with the admin code)":
        "Birinchi administrator logini (Enter: hozir emas, keyin admin kodi bilan ro'yxatdan o'tiladi)",
    "Administrator name seen by others": "Administratorning boshqalarga ko'rinadigan ismi",
    "Administrator password (at least 8 characters, not shown)": "Administrator paroli (kamida 8 belgi, ekranda ko'rinmaydi)",
    "Password again": "Parolni takrorlang",
    "Password accepted": "Parol qabul qilindi",
    "The passwords differ, try again": "Parollar bir xil emas, qayta yozing",
    "The password is too short, at least 8 characters": "Parol juda qisqa, kamida 8 belgi",
    "This login is not allowed: 3-20 letters, digits or _": "Bu login yaramaydi: 3-20 ta harf, raqam yoki _",
    "This login already exists, it stays as it is": "Bu login allaqachon bor, o'zgarmaydi",
    "Show this server in the list of open servers? (its address becomes visible to everyone)":
        "Server ochiq serverlar ro'yxatida ko'rinsinmi? (manzili hammaga ko'rinadi)",
    "Room computer tokens. Without them room files, links and radio still work.":
        "Xona kompyuteri tokenlari. Ularsiz ham xona fayllari, havolalar va radio ishlaydi.",
    "Yandex Music token (press Enter if you have none)": "Yandeks Musiqa tokeni (bo'lmasa Enter bosing)",
    "VK token (press Enter if you have none)": "VK tokeni (bo'lmasa Enter bosing)",
    "Yandex Music token (Enter keeps it, - removes it)": "Yandeks Musiqa tokeni (Enter - eskisi qoladi, - belgisi - olib tashlash)",
    "VK token (Enter keeps it, - removes it)": "VK tokeni (Enter - eskisi qoladi, - belgisi - olib tashlash)",
    "Checking the token...": "Token tekshirilmoqda...",
    "Yandex Music connected": "Yandeks Musiqa ulandi",
    "Yandex Music: the token is wrong": "Yandeks Musiqa: token noto'g'ri",
    "Yandex Music connected, but there is no Yandex Plus (songs will be 30 seconds long)":
        "Yandeks Musiqa ulandi, lekin Yandeks Plus yo'q (qo'shiqlar 30 soniyalik bo'ladi)",
    "VK connected": "VK ulandi",
    "VK: the token is wrong": "VK: token noto'g'ri",
    "Type it again or press Enter to skip": "Qayta yozing yoki o'tkazib yuborish uchun Enter bosing",
    "Yandex Music: token set": "Yandeks Musiqa: token kiritilgan",
    "Yandex Music: no token": "Yandeks Musiqa: token kiritilmagan",
    "VK: token set": "VK: token kiritilgan",
    "VK: no token": "VK: token kiritilmagan",
    "Removed": "Olib tashlandi",
    "Kept": "O'zgarmadi",
    "Tokens saved. The server takes them at once, nothing restarts.":
        "Tokenlar saqlandi. Server ularni darhol oladi, hech narsa qayta ishga tushmaydi.",
    "Settings saved.": "Sozlamalar saqlandi.",
    "Administrator created": "Administrator yaratildi",
    "Administrator password (shown only now, write it down)": "Administrator paroli (faqat hozir ko'rsatiladi, yozib oling)",
    "Address": "Manzil",
    "Port": "Port",
    "Link": "Havola",
    "Send your friends the address and the port, or the link.": "Do'stlaringizga manzil va portni yoki havolani yuboring.",
    "Certificate fingerprint (technical)": "Sertifikat barmoq izi (texnik)",
    "Checking from the internet whether port %s is open...": "%s port internetdan ochiqmi, tekshirilmoqda...",
    "The port is open: people can connect.": "Port ochiq: odamlar ulana oladi.",
    "The port is NOT reachable from the internet. Open %s TCP and UDP in the firewall and in your provider's panel "
    "(Hetzner, Timeweb, Aeza and others have an outside firewall), or on your router for a home computer.":
        "Port internetdan KO'RINMAYAPTI. %s TCP va UDP portni firewall'da va provayder panelida oching (Hetzner, Timeweb, "
        "Aeza va boshqalarda tashqi firewall bor), uy kompyuteri bo'lsa routerda oching.",
    "The official server could not be asked, the port was not checked.": "Rasmiy serverdan so'rab bo'lmadi, port tekshirilmadi.",
    "Server": "Server",
    "running": "ishlayapti",
    "stopped": "to'xtagan",
    "Version": "Versiya",
    "Online now": "Hozir onlayn",
    "Most at once": "Eng ko'p bir vaqtda",
    "Rooms": "Xonalar",
    "Accounts": "Hisoblar",
    "Free disk space": "Diskda bo'sh joy",
    "Open servers list": "Ochiq serverlar ro'yxati",
    "listed": "ro'yxatda",
    "not listed": "ro'yxatda emas",
    "Data folder": "Ma'lumot papkasi",
    "Up for": "Ishlab turibdi",
    "New first administrator code": "Yangi birinchi administrator kodi",
    "Register in Shams Talk with this code in the Admin code field. It works once.":
        "Shams Talk'da ro'yxatdan o'tayotganda shu kodni Admin kodi maydoniga yozing. U bir marta ishlaydi.",
    "Backup written": "Zaxira yozildi",
    "Restore from %s? The current data is kept aside in %s.": "%s dan tiklansinmi? Hozirgi ma'lumot %s ga olib qo'yiladi.",
    "Restored. Starting the server.": "Tiklandi. Server ishga tushirilmoqda.",
    "Not a Shams Talk backup": "Bu Shams Talk zaxirasi emas",
    "Restarting...": "Qayta ishga tushirilmoqda...",
    "Done": "Bajarildi",
    "No service is installed: start the server with: shamstalk-server run":
        "Xizmat o'rnatilmagan: serverni shunday ishga tushiring: shamstalk-server run",
    "Checking for a new server version...": "Serverning yangi versiyasi tekshirilmoqda...",
    "The update address is not set yet.": "Yangilanish manzili hali belgilanmagan.",
    "You have the newest version": "Sizda eng oxirgi versiya",
    "New version %s: downloading": "Yangi versiya %s: yuklanmoqda",
    "The signature is wrong: the update was refused": "Imzo noto'g'ri: yangilanish rad etildi",
    "The file is damaged: the update was refused": "Fayl buzilgan: yangilanish rad etildi",
    "Updated to %s. A copy of the old version: %s": "%s ga yangilandi. Eski versiya nusxasi: %s",
    "Remove Shams Talk server from this computer?": "Shams Talk server shu kompyuterdan o'chirilsinmi?",
    "Delete the data too (accounts, rooms, files)? Without it a new install starts empty.":
        "Ma'lumot ham o'chirilsinmi (hisoblar, xonalar, fayllar)? O'chirilsa, qayta o'rnatish bo'sh boshlanadi.",
    "Removed. The data stays in %s": "O'chirildi. Ma'lumot %s da qoldi",
    "Removed together with the data.": "Ma'lumot bilan birga o'chirildi.",
    "This needs root: run it with sudo": "Buning uchun root kerak: sudo bilan ishga tushiring",
    "yes": "ha", "no": "yo'q", "y/n": "h/y",
    "Answer y or n": "h (ha) yoki y (yo'q) deb javob bering",
    "Type a number": "Raqam yozing",
    "Unknown command: %s": "Noma'lum buyruq: %s",
    "Commands": "Buyruqlar",
    "HELP": """shamstalk-server BUYRUQ [--wd PAPKA] [--lang en|uz|ru]

  run            serverni shu oynada ishga tushirish (xizmatsiz)
  status         ishlayaptimi, versiya, onlayn, disk
  key            manzil, port va ulanish havolasi
  admin-code     yangi birinchi administrator kodi
  setup          sozlash savollari qaytadan
  tokens [yam|vk]  xona kompyuteri tokenlari
  backup [FAYL]  ma'lumot papkasini bitta arxivga
  restore FAYL   zaxiradan tiklash
  log [N]        jurnalning oxirgi N qatori (standart 50)
  restart        qayta ishga tushirish
  update         yangi server versiyasini olish (imzo tekshiriladi)
  music [list|add YO'L|remove YO'L]  xona kompyuteri uchun musiqa papkalari
  uninstall      shu kompyuterdan o'chirish
  help           shu ro'yxat""",
}

RU = {
    'Allowed music folders': 'Разрешённые папки с музыкой',
    'Playing server folders is off on this server (music_paths = no)': 'На этом сервере воспроизведение из папок выключено (music_paths = no)',
    'Music folders (the room computer: u+ path, u- path):': 'Папки с музыкой (в компьютере комнаты: u+ путь, u- путь):',
    'The installer of version %s was started.': 'Запущен установщик версии %s.',
    'Server setup': 'Настройка сервера',
    'UDP port (0: the same as the port)': 'Порт UDP (0: такой же, как порт)',
    '&Find my outside address': '&Определить внешний адрес',
    'First administrator login (empty: register later with the admin code)': 'Логин первого администратора (пусто: позже регистрация с кодом администратора)',
    '&Save': '&Сохранить',
    '&Cancel': 'О&тмена',
    'Room computer tokens': 'Токены компьютера комнаты',
    'Status:': 'Состояние:',
    'Address and port:': 'Адрес и порт:',
    'Link:': 'Ссылка:',
    '&Copy the link': '&Копировать ссылку',
    'Admin code:': 'Код администратора:',
    'New &admin code': 'Новый код &администратора',
    'Log:': 'Журнал:',
    '&Stop': '&Остановить',
    '&Start': '&Запустить',
    'S&etup...': '&Настройка...',
    '&Tokens...': '&Токены...',
    '&Backup...': '&Резервная копия...',
    'Check the &port': '&Проверить порт',
    'Start the server when I sign in to &Windows': 'Запускать сервер при входе в &Windows',
    'Restart the server now?': 'Перезапустить сервер сейчас?',
    'The window closes, the server keeps running. Open the window again to stop it.': 'Окно закрывается, сервер продолжает работать. Чтобы остановить, откройте окно снова.',
    "Language / Til / Язык": "Language / Til / Язык",
    "Shams Talk server setup. Press Enter to take the answer in brackets.":
        "Настройка сервера Shams Talk. Нажмите Enter, чтобы принять ответ в скобках.",
    "Server name": "Название сервера",
    "Main room name": "Название главной комнаты",
    'A new server version is available': 'Есть новая версия сервера',
    'Update: sudo shamstalk-server update': 'Обновление: sudo shamstalk-server update',
    'Update: the Updates button in the server window': 'Обновление: кнопка Обновления в окне сервера',
    '&Updates...': '&Обновления...',
    'Version %s is ready. Install it now? The server stops for a moment.': 'Версия %s готова. Установить сейчас? Сервер ненадолго остановится.',
    'The update could not be checked': 'Не удалось проверить обновление',
    "This processor has no SSE4.2 or POPCNT: NumPy 2.3 is used (newer NumPy needs them).": "В этом процессоре нет SSE4.2 или POPCNT: ставится NumPy 2.3 (новому NumPy они нужны).",
    "The room name must be 2-40 characters": "Название комнаты: от 2 до 40 символов",
    "Main room name:": "Название главной комнаты:",
    "Port (TCP and UDP)": "Порт (TCP и UDP)",
    "A separate UDP port?": "Отдельный порт для UDP?",
    "UDP port": "Порт UDP",
    "Address people will type (domain or outside IP)": "Адрес, который будут вводить люди (домен или внешний IP)",
    "Finding the outside address...": "Определяется внешний адрес...",
    "How many people at most": "Сколько человек максимум",
    "May guests come in without an account?": "Могут ли гости входить без учётной записи?",
    "First administrator login (Enter: none, register later with the admin code)":
        "Логин первого администратора (Enter: не сейчас, позже регистрация с кодом администратора)",
    "Administrator name seen by others": "Имя администратора, которое видят другие",
    "Administrator password (at least 8 characters, not shown)": "Пароль администратора (не менее 8 символов, не отображается)",
    "Password again": "Повторите пароль",
    "Password accepted": "Пароль принят",
    "The passwords differ, try again": "Пароли не совпадают, повторите",
    "The password is too short, at least 8 characters": "Пароль слишком короткий, нужно не менее 8 символов",
    "This login is not allowed: 3-20 letters, digits or _": "Такой логин нельзя: 3-20 букв, цифр или _",
    "This login already exists, it stays as it is": "Такой логин уже есть, он не меняется",
    "Show this server in the list of open servers? (its address becomes visible to everyone)":
        "Показывать сервер в списке открытых серверов? (его адрес увидят все)",
    "Room computer tokens. Without them room files, links and radio still work.":
        "Токены компьютера комнаты. Без них работают файлы комнаты, ссылки и радио.",
    "Yandex Music token (press Enter if you have none)": "Токен Яндекс Музыки (если нет, нажмите Enter)",
    "VK token (press Enter if you have none)": "Токен VK (если нет, нажмите Enter)",
    "Yandex Music token (Enter keeps it, - removes it)": "Токен Яндекс Музыки (Enter - оставить, знак - удалить)",
    "VK token (Enter keeps it, - removes it)": "Токен VK (Enter - оставить, знак - удалить)",
    "Checking the token...": "Проверка токена...",
    "Yandex Music connected": "Яндекс Музыка подключена",
    "Yandex Music: the token is wrong": "Яндекс Музыка: неверный токен",
    "Yandex Music connected, but there is no Yandex Plus (songs will be 30 seconds long)":
        "Яндекс Музыка подключена, но нет Яндекс Плюс (песни будут по 30 секунд)",
    "VK connected": "VK подключён",
    "VK: the token is wrong": "VK: неверный токен",
    "Type it again or press Enter to skip": "Введите снова или нажмите Enter, чтобы пропустить",
    "Yandex Music: token set": "Яндекс Музыка: токен введён",
    "Yandex Music: no token": "Яндекс Музыка: токен не введён",
    "VK: token set": "VK: токен введён",
    "VK: no token": "VK: токен не введён",
    "Removed": "Удалено",
    "Kept": "Без изменений",
    "Tokens saved. The server takes them at once, nothing restarts.":
        "Токены сохранены. Сервер применяет их сразу, ничего не перезапускается.",
    "Settings saved.": "Настройки сохранены.",
    "Administrator created": "Администратор создан",
    "Administrator password (shown only now, write it down)": "Пароль администратора (показывается только сейчас, запишите)",
    "Address": "Адрес",
    "Port": "Порт",
    "Link": "Ссылка",
    "Send your friends the address and the port, or the link.": "Отправьте друзьям адрес и порт или ссылку.",
    "Certificate fingerprint (technical)": "Отпечаток сертификата (технический)",
    "Checking from the internet whether port %s is open...": "Проверка из интернета, открыт ли порт %s...",
    "The port is open: people can connect.": "Порт открыт: люди могут подключаться.",
    "The port is NOT reachable from the internet. Open %s TCP and UDP in the firewall and in your provider's panel "
    "(Hetzner, Timeweb, Aeza and others have an outside firewall), or on your router for a home computer.":
        "Порт НЕ доступен из интернета. Откройте %s TCP и UDP в файрволе и в панели провайдера (у Hetzner, Timeweb, "
        "Aeza и других есть внешний файрвол), а для домашнего компьютера - на роутере.",
    "The official server could not be asked, the port was not checked.": "Не удалось спросить официальный сервер, порт не проверен.",
    "Server": "Сервер",
    "running": "работает",
    "stopped": "остановлен",
    "Version": "Версия",
    "Online now": "Сейчас онлайн",
    "Most at once": "Максимум одновременно",
    "Rooms": "Комнаты",
    "Accounts": "Учётные записи",
    "Free disk space": "Свободно на диске",
    "Open servers list": "Список открытых серверов",
    "listed": "в списке",
    "not listed": "не в списке",
    "Data folder": "Папка данных",
    "Up for": "Работает",
    "New first administrator code": "Новый код первого администратора",
    "Register in Shams Talk with this code in the Admin code field. It works once.":
        "При регистрации в Shams Talk введите этот код в поле Код администратора. Он работает один раз.",
    "Backup written": "Резервная копия записана",
    "Restore from %s? The current data is kept aside in %s.": "Восстановить из %s? Текущие данные будут сохранены в %s.",
    "Restored. Starting the server.": "Восстановлено. Сервер запускается.",
    "Not a Shams Talk backup": "Это не резервная копия Shams Talk",
    "Restarting...": "Перезапуск...",
    "Done": "Готово",
    "No service is installed: start the server with: shamstalk-server run":
        "Служба не установлена: запустите сервер так: shamstalk-server run",
    "Checking for a new server version...": "Проверка новой версии сервера...",
    "The update address is not set yet.": "Адрес обновлений пока не задан.",
    "You have the newest version": "У вас последняя версия",
    "New version %s: downloading": "Новая версия %s: загрузка",
    "The signature is wrong: the update was refused": "Подпись неверна: обновление отклонено",
    "The file is damaged: the update was refused": "Файл повреждён: обновление отклонено",
    "Updated to %s. A copy of the old version: %s": "Обновлено до %s. Копия старой версии: %s",
    "Remove Shams Talk server from this computer?": "Удалить сервер Shams Talk с этого компьютера?",
    "Delete the data too (accounts, rooms, files)? Without it a new install starts empty.":
        "Удалить и данные (учётные записи, комнаты, файлы)? Тогда новая установка начнётся с нуля.",
    "Removed. The data stays in %s": "Удалено. Данные остались в %s",
    "Removed together with the data.": "Удалено вместе с данными.",
    "This needs root: run it with sudo": "Нужны права root: запустите через sudo",
    "yes": "да", "no": "нет", "y/n": "д/н",
    "Answer y or n": "Ответьте д (да) или н (нет)",
    "Type a number": "Введите число",
    "Unknown command: %s": "Неизвестная команда: %s",
    "Commands": "Команды",
    "HELP": """shamstalk-server КОМАНДА [--wd ПАПКА] [--lang en|uz|ru]

  run            запустить сервер в этом окне (без службы)
  status         работает ли, версия, онлайн, диск
  key            адрес, порт и ссылка для подключения
  admin-code     новый код первого администратора
  setup          вопросы настройки заново
  tokens [yam|vk]  токены компьютера комнаты
  backup [ФАЙЛ]  папка данных в один архив
  restore ФАЙЛ   восстановить из копии
  log [N]        последние N строк журнала (по умолчанию 50)
  restart        перезапустить
  update         получить новую версию сервера (подпись проверяется)
  music [list|add ПУТЬ|remove ПУТЬ]  папки с музыкой для компьютера комнаты
  uninstall      удалить с этого компьютера
  help           этот список""",
}

EN_HELP = """shamstalk-server COMMAND [--wd FOLDER] [--lang en|uz|ru]

  run            run the server in this window (no service)
  status         running or not, version, online, disk
  key            address, port and the link to connect
  admin-code     a new first administrator code
  setup          the setup questions again
  tokens [yam|vk]  room computer tokens
  backup [FILE]  the data folder into one archive
  restore FILE   restore from a backup
  log [N]        the last N lines of the log (50 by default)
  restart        restart
  update         get a new server version (the signature is checked)
  music [list|add PATH|remove PATH]  music folders for the room computer
  uninstall      remove from this computer
  help           this list"""

YES = {"y", "yes", "h", "ha", "д", "да", "1"}
NO = {"n", "no", "y'", "yo'q", "yoq", "н", "нет", "0"}


def T(text):
    if text == "HELP":
        return {"uz": UZ, "ru": RU}.get(LANG, {}).get("HELP", EN_HELP)
    return {"uz": UZ, "ru": RU}.get(LANG, {}).get(text, text)


def set_lang(code):
    global LANG
    LANG = code if code in ("en", "uz", "ru") else "en"
