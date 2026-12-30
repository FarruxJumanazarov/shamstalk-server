<h1>Shams Talk server</h1>

<p>Run your own server for Shams Talk, an accessible spatial voice chat program: people walk around rooms and hear each other from where they stand. The server works on Linux (VPS) and on Windows, and everything in it, including the console setup, can be used with a screen reader.</p>

<p>This repository holds the Linux server itself (the app folder, install.sh), so git clone is enough to install it. The Windows installer is too big for a repository and is only in Releases. The code is visible, but it is not open source: see <a href="LICENSE">LICENSE</a>.</p>

<p><a href="#english">English</a> | <a href="#ozbekcha">O'zbekcha</a> | <a href="#russkiy">Русский</a></p>

<p>Downloads: <a href="https://github.com/FarruxJumanazarov/shamstalk-server/releases/latest">latest release</a>. Every package is signed. The program and the server refuse an update whose signature, size or sha256 does not match.</p>

<hr>

<a name="english"></a>
<h2>English</h2>

<p>Contents:</p>

- [1. Requirements](#en-1)
- [2. Install on a Linux VPS](#en-2)
- [3. Install on Windows](#en-3)
- [4. Running from a home computer](#en-4)
- [5. Becoming an administrator](#en-5)
- [6. Commands](#en-6)
- [7. Updating](#en-7)
- [8. Backup and moving to another VPS](#en-8)
- [9. The data folder](#en-9)
- [10. The room computer, tokens and server folders](#en-10)
- [11. The list of public servers and verified servers](#en-11)
- [12. Troubleshooting](#en-12)

<a name="en-1"></a>
<h3>1. Requirements</h3>

- A VPS with Debian 11 or 12, Ubuntu 20.04 or newer, or another Linux with systemd. A 64-bit (x64) processor.
- 1 core and 1 GB of memory is enough. Use 2 GB if the room computer will play music. At least 2-3 GB of free disk space.
- Bandwidth: about 10 people talking need roughly 1 Mbit/s going out of the server. Music broadcasts need several times more.
- Or Windows 10 or 11 (x64) for the Windows server.
- To connect to a VPS from Windows, PowerShell is enough: ssh is built in.

When you buy a VPS, the provider gives you its IP address (for example 95.46.12.7) and the root password.

<a name="en-2"></a>
<h3>2. Install on a Linux VPS</h3>

<p>Step 1. Open PowerShell and connect to the VPS:</p>

```
ssh root@95.46.12.7
```

<p>The first time you are asked "Are you sure you want to continue connecting": type yes and press Enter. Then type the root password (it is not shown on the screen, this is normal) and press Enter.</p>

<p>Step 2. Get the server and run the installer. With git (if it is missing: sudo apt install git):</p>

```
git clone https://github.com/FarruxJumanazarov/shamstalk-server.git
cd shamstalk-server && sudo ./install.sh
```

<p>Or without git, as an archive:</p>

```
wget https://github.com/FarruxJumanazarov/shamstalk-server/releases/latest/download/shamstalk-server-linux-x64.tar.gz
tar xf shamstalk-server-linux-x64.tar.gz
cd shamstalk-server && sudo ./install.sh
```

<p>The installer does the following by itself:</p>

- installs Python and the needed libraries with apt (needs internet, takes a minute or two);
- creates the shamstalk system user;
- puts the program in /opt/shamstalk-server and the data in /var/lib/shamstalk;
- creates and enables the shamstalk-server service: the server starts by itself when the VPS boots and keeps running after you close SSH;
- opens the port (TCP and UDP) in ufw or firewalld if one of them is on;
- then asks the setup questions.

<p>Step 3. Answer the setup questions. They are plain text without frames or colours, so a screen reader reads them. The default answer is in brackets; Enter takes it. Yes/no answers are y and n in English, h and y in Uzbek, д and н in Russian.</p>

1. Language: 1) English 2) O'zbekcha 3) Русский. The other questions and all answers use this language. You can change it later with "shamstalk-server setup", or for one command with --lang. The log is always in English.
2. Server name, for example Friends. Then the name of the main room, where everyone comes in (Enter: the same as the server name).
3. Port (10450), then whether UDP needs a separate port (no).
4. The address people will type. The server finds its external IP with the help of the official server and offers it. If you have a domain, type it.
5. The most people at once (100).
6. Whether guests may enter without an account.
7. The first administrator's login (Enter: not now, later with an admin code), then the name others will see, the password (at least 8 characters, not shown on the screen) and the password again.
8. Whether the server is shown in the list of public servers (no).
9. A Yandex Music token and a VK token (Enter if you have none). See section 10.

<p>At the end the certificate is made and you get the address, the port and a shams:// link. Send your friends the address and port, or the link. The server then restarts and checks, through the official server, whether the port can be reached from the internet. If it cannot, it tells you what to do.</p>

<p>Step 4. Some providers (Hetzner, Timeweb, Aeza and others) have a separate firewall in their web panel. If it is on, open port 10450 there for both TCP and UDP.</p>

<p>Installing without questions:</p>

```
sudo ./install.sh --name "Friends" --room "Friends" --port 10450 --admin ali --lang en --yes
```

<p>In this case the administrator password is generated and shown on the screen only once: write it down at once. The external address is found by itself; if you have a domain, add --host example.com.</p>

<p>Step 5. Check:</p>

- on the VPS run "shamstalk-server status": the server name, whether it is running, the version, uptime, people online, rooms and accounts, the public list state, the port, free disk space and the data folder;
- in Shams Talk on your computer press F2 (the server manager), add the address and port and log in with the administrator login.

<a name="en-3"></a>
<h3>3. Install on Windows</h3>

<p>Step 1. Download and run <a href="https://github.com/FarruxJumanazarov/shamstalk-server/releases/latest/download/ShamsTalkServer_Setup.exe">ShamsTalkServer_Setup.exe</a>. Administrator rights are not needed: it is installed only for the current Windows user. The installer speaks English, Uzbek or Russian depending on the Windows language.</p>

<p>Step 2. The installer asks for the folder (default: AppData\Local\Programs\Shams Talk Server) and offers "Start the server when I sign in to Windows".</p>

<p>Step 3. The server window opens and shows the setup window the first time: language, server name, port, UDP port (0: the same as the port), external address (with a "Find my outside address" button), the most people, guests, the public list, and the first administrator (login, name, password, password again).</p>

<p>Step 4. After saving, the server starts. The server window shows:</p>

- the state: name, whether it is running, people online;
- the address and port;
- the link and a "Copy the link" button;
- the admin code and a "New admin code" button;
- the log (the last 200 lines);
- buttons: Stop (or Start), Setup, Tokens, Backup, Check the port;
- the list of music folders the room computer may play;
- the "Start the server when I sign in to Windows" checkbox.

<p>Closing the window does not stop the server (you are told this the first time). To stop it, open the window again. The data is kept in AppData\Local\ShamsTalkServer. The same folder has shamstalk-server.exe, which runs the commands from section 6 on Windows too, for example "shamstalk-server.exe status".</p>

<p>When the Windows computer is turned off or goes to sleep, the server stops too. If it must always run, a VPS is better.</p>

<a name="en-4"></a>
<h3>4. Running from a home computer</h3>

- Inside one Wi-Fi network it works at once with the server computer's local address (for example 192.168.1.5).
- For friends on the internet:
  1. Ask your internet provider whether you have a public (static external) IP. Without one the server cannot be reached from outside your home; use a VPS.
  2. Open your router's control panel (usually 192.168.1.1 or 192.168.0.1).
  3. In "Port forwarding" or "Virtual server", forward port 10450 TCP and UDP to the server computer.
  4. Allow the server if Windows Firewall asks.
  5. Check with "Check the port" in the server window.
- Voice works even when UDP is closed: it goes over TCP, with a little more delay.
- Your home internet sends the sound to every listener. If your upload speed is low, the sound will stutter.

<a name="en-5"></a>
<h3>5. Becoming an administrator</h3>

- Log in to Shams Talk with the administrator login made during setup. The first administrator becomes the main administrator.
- The administrator windows (F9 and others) work the same as on the official server: rooms, rights, message of the day, flood protection, bans.
- F9 also has "Show in the list of public servers (the address becomes visible to everyone)". When it is on, the list state is shown too.
- If you made no administrator, or need a new one: "shamstalk-server admin-code" gives a new code. The person types it in the "Admin code" field when registering. A code works once.

<a name="en-6"></a>
<h3>6. Commands</h3>

<p>The same on Linux (over SSH) and on Windows (shamstalk-server.exe):</p>

```
shamstalk-server status          is it running, version, online, disk
shamstalk-server key             address, port, link and certificate fingerprint
shamstalk-server admin-code      a new first-administrator code
shamstalk-server setup           the setup questions again
shamstalk-server tokens          Yandex and VK tokens (tokens yam, tokens vk for one)
shamstalk-server backup [FILE]   the data folder into one archive
shamstalk-server restore FILE    restore from a backup
shamstalk-server log [N]         the last N lines of the log (default 50)
shamstalk-server restart         restart the server
shamstalk-server update          get the new server version, the signature is checked
shamstalk-server music list      server folders the room computer may play
shamstalk-server music add PATH
shamstalk-server music remove PATH
shamstalk-server uninstall       remove it (you are asked whether to keep the data)
shamstalk-server run             run the server in this window, without the service
shamstalk-server help            the list of commands
```

<p>Commands are always in English. Answers are in the chosen language. The language for one command: --lang en, --lang uz, --lang ru. To work with another data folder: --wd FOLDER.</p>

<a name="en-7"></a>
<h3>7. Updating</h3>

```
sudo shamstalk-server update
```

- The server takes server-update.json from the latest release here. It has the size, the sha256 and our signature for every package. If the signature, size or sha256 does not match, nothing changes.
- Linux: the old version is copied to /opt/shamstalk-server.old, the files are replaced, the libraries are updated and the server restarts.
- Windows: the new installer, with its signature checked, runs and replaces the server.
- Even if GitHub itself were broken into, a fake version would not pass: the signing key exists only on the developer's computer.
- An update never changes the certificate.
- From 2.0.4 the server checks the signed list itself every 6 hours and tells its owner and the administrators who may change its settings when a new version is out (once per version; an important one at every login). It shows in shamstalk-server status and in the Windows server window too. To turn it off: update_check = no in shams_server.ini. A server older than 2.0.4 does not know this yet: update it once by hand.
- If you installed with git clone, this also works: git pull, then sudo ./install.sh in the same folder. The installer replaces the program and keeps the data. Files that come with git pull are not checked with our signature, so shamstalk-server update is the main way.

<a name="en-8"></a>
<h3>8. Backup and moving to another VPS</h3>

1. On the old VPS run "shamstalk-server backup". It makes shamstalk-backup-DATE.tar.gz in the current folder: the database (copied safely even while the server runs), the certificate, room files, backgrounds, settings and tokens. Only the owner can read the file.
2. Copy the archive to the new VPS, for example with scp.
3. On the new VPS install the server (section 2), then run "shamstalk-server restore shamstalk-backup-DATE.tar.gz". You are asked to confirm; the current data is moved aside to a .old folder and the server restarts.

<p>Because the certificate is in the backup, users do not get a "the server has changed" warning. A verified server stays verified.</p>

<a name="en-9"></a>
<h3>9. The data folder</h3>

<p>Linux: /var/lib/shamstalk. Windows: AppData\Local\ShamsTalkServer.</p>

- shams_server.ini: port, udp_port, host (the address to listen on), public_host (the address people type), min_free_gb (disk space to keep free, default 2), lang, log_size_mb, update_check (yes: look for a new server version). Passwords are never written to this file;
- shams.db: the database (accounts, rooms, rights, settings);
- cert.pem and key.pem: the certificate (made once, never changes);
- services.json: tokens (only the server can read it);
- files, bg: room files and backgrounds;
- logs/server.log: the log, in English, limited in size. Private messages and chat text are not written to it;
- status.json: for the "status" command.

<p>The other settings are in the database and are changed from Shams Talk with F9.</p>

<a name="en-10"></a>
<h3>10. The room computer, tokens and server folders</h3>

<p>The room computer runs on the server the room is on: downloading, decoding, effects, Opus encoding and sending to listeners all use that server's processor and internet. The official server's tokens are not given to private servers.</p>

<p>Without tokens, room files, ordinary links (the u command) and radio work. For Yandex Music and VK the server owner puts in their own token:</p>

- during setup, at the end of the questions (the token is not shown and is checked at once: connected, wrong token, or for Yandex "connected, but no Yandex Plus", in which case songs are 30 seconds long);
- later on Linux: "shamstalk-server tokens" (or tokens yam, tokens vk). The state of each service is said, then: a new token is checked and saved, Enter keeps the old one, "-" removes it;
- on Windows: the Tokens button in the server window.

<p>The server does not restart: it notices the change by itself, and music that is playing does not stop. In the room computer, "sv" lists the services with an error next to any that has no token or a wrong one.</p>

<p>Playing from server folders:</p>

1. An administrator types to the room computer: u+ /home/music (on Windows u+ D:\Music). The answer tells how many audio files were found. The owner sets nothing up: the installer gives the server read-only access to all files (older servers get it with "shamstalk-server update").
2. The administrator tells the path to whoever they want.
3. That person types u /home/music (the whole folder with its subfolders), u /home/music/01 Song.mp3 (one file) or u? /home/music (shuffled, starting from a random song).

<p>Other commands: u+ alone lists the allowed paths (administrators only), u- PATH takes the permission away, o 1 and o 2 play in order from the start or from the end. Protection: a whole disk, system folders and the server's own folder cannot be added; only audio and video files open; a missing or forbidden path gets the same answer; someone who types 10 wrong paths in a minute waits 5 minutes; the room hears only the song name, never the path. F9 has "Playing from server folders": everybody, registered users only, or administrators only.</p>

<p>Saving the playing song to the room (dl): "dl" saves what is playing, "dl 3" saves song 3 of the list to the room files (Ctrl+F). It works for VK, Yandex Music (with Plus), server folders, file links and web pages; radio is not saved. Anyone who can use the room computer can do it, with no size or count limit; it stops only when the disk is full. Such a file deletes itself after the time set in F9, in seconds: 300 = 5 minutes (default), 3600 = 60 minutes, 0 = never.</p>

<a name="en-11"></a>
<h3>11. The list of public servers and verified servers</h3>

1. Answer "yes" to "Show in the list of public servers" during setup, or turn it on later in F9. By default a server is not listed.
2. Every 5 minutes the server tells the official server its name, message of the day, people online and port.
3. The official server connects back to check that the server really works and to check its certificate. A server that cannot be reached from the internet is not listed.
4. If nothing comes for 15 minutes, the server drops off the list by itself.

<p>Users can report a server from the list. There are three levels: official (only Shams Talk's own server), verified (servers whose owners the developers trust) and private. The list of verified servers is signed with a separate key, so nobody can fake "verified" in a server name. Verification is tied to the server's certificate: another server with the same name is not verified, and changing the certificate removes the verification. The program refreshes the list before connecting and every 6 hours; a list older than 7 days shows no verified mark.</p>

<a name="en-12"></a>
<h3>12. Troubleshooting</h3>

- "Could not connect to the server": check the address and port; the owner should look at "shamstalk-server status"; check that 10450 TCP and UDP are open on the VPS and in the provider's panel.
- It connects, but there is no sound or it stutters: UDP may be closed (sound then goes over TCP); university and office Wi-Fi often block foreign servers and UDP, so try mobile internet; a home server may have a low upload speed.
- "The server looks changed": ask the owner; if you do not know why, do not connect.
- "This server is old": the owner must update it.
- Yandex or VK does not work in the room computer: type "sv" and read the error next to the service; the owner should add a token.
- The server does not start and the log says "port ... cannot be used": another program or server is already using that port.

<p>Suggestions and bug reports: in Shams Talk, Help menu, "Send a suggestion or a bug".</p>

<hr>

<a name="ozbekcha"></a>
<h2>O'zbekcha</h2>

<p>Shams Talk uchun o'z serveringizni ochish. Shams Talk ko'zi ojizlar ham bemalol ishlata oladigan koordinatali ovozli muloqot dasturi: odamlar xonalarda yuradi va bir-birini turgan joyidan eshitadi. Server Linux (VPS) va Windows'da ishlaydi, hammasi, jumladan konsoldagi sozlash ham, ekran o'quvchi bilan ishlaydi.</p>

<p>Bu repozitoriyda Linux serverining o'zi turibdi (app papkasi, install.sh), shuning uchun o'rnatishga git clone yetadi. Windows o'rnatgichi repoga sig'maydi, u faqat Releases'da. Kod ko'rinib turadi, lekin bu open source emas: <a href="LICENSE">LICENSE</a> ga qarang.</p>

<p>Mundarija:</p>

- [1. Nima kerak](#uz-1)
- [2. Linux VPS'ga o'rnatish](#uz-2)
- [3. Windows'ga o'rnatish](#uz-3)
- [4. Uy kompyuteridan internetga chiqarish](#uz-4)
- [5. Admin bo'lish](#uz-5)
- [6. Buyruqlar](#uz-6)
- [7. Yangilash](#uz-7)
- [8. Zaxira va boshqa VPS'ga ko'chish](#uz-8)
- [9. Ish papkasi](#uz-9)
- [10. Xona kompyuteri, tokenlar, server papkalari](#uz-10)
- [11. Ochiq serverlar ro'yxati va tasdiqlangan serverlar](#uz-11)
- [12. Muammo bo'lsa](#uz-12)

<a name="uz-1"></a>
<h3>1. Nima kerak</h3>

- VPS: Debian 11 yoki 12, Ubuntu 20.04 yoki yangisi (systemd bor boshqa Linux ham bo'ladi). 64 bitli protsessor (x64).
- 1 yadro va 1 GB xotira yetadi. Xona kompyuterida musiqa qo'yiladigan bo'lsa, 2 GB. Diskda kamida 2-3 GB bo'sh joy.
- Internet: taxminan 10 kishi gaplashsa, serverdan 1 Mbit/s chiqadi. Musiqa translyatsiyasida bir necha barobar ko'p.
- Yoki Windows server uchun Windows 10 yoki 11 (x64).
- Windows'dan VPS'ga ulanish uchun PowerShell yetadi: unda ssh o'zi bor.

<p>VPS sotib olganingizda provayder IP manzil (masalan 95.46.12.7) va root parolini beradi.</p>

<a name="uz-2"></a>
<h3>2. Linux VPS'ga o'rnatish</h3>

<p>1-qadam. PowerShell'ni oching va VPS'ga ulaning:</p>

```
ssh root@95.46.12.7
```

<p>Birinchi marta "Are you sure you want to continue connecting" so'raladi: yes yozib Enter bosing. Keyin root parolini yozing (ekranda ko'rinmaydi, bu odatiy) va Enter bosing.</p>

<p>2-qadam. Serverni yuklab olib, o'rnatgichni ishga tushiring. git bilan (u yo'q bo'lsa: sudo apt install git):</p>

```
git clone https://github.com/FarruxJumanazarov/shamstalk-server.git
cd shamstalk-server && sudo ./install.sh
```

<p>Yoki git'siz, arxiv bilan:</p>

```
wget https://github.com/FarruxJumanazarov/shamstalk-server/releases/latest/download/shamstalk-server-linux-x64.tar.gz
tar xf shamstalk-server-linux-x64.tar.gz
cd shamstalk-server && sudo ./install.sh
```

<p>O'rnatgich o'zi quyidagilarni qiladi:</p>

- Python va kerakli kutubxonalarni apt orqali o'rnatadi (internet kerak, bir-ikki daqiqa);
- shamstalk tizim foydalanuvchisini yaratadi;
- dasturni /opt/shamstalk-server ga, ma'lumotni /var/lib/shamstalk ga qo'yadi;
- shamstalk-server xizmatini yaratadi va yoqadi: VPS qayta yonsa server o'zi ishga tushadi, SSH yopilsa ham ishlayveradi;
- ufw yoki firewalld yoqiq bo'lsa, portni (TCP va UDP) o'zi ochadi;
- keyin sozlash savollarini beradi.

<p>3-qadam. Sozlash savollariga javob bering. Savollar oddiy matnda, ramka va ranglarsiz, NVDA o'qiydi. Standart javob qavs ichida, Enter bosilsa o'sha olinadi. Ha/yo'q savollarida o'zbekchada h va y, ruschada д va н, inglizchada y va n.</p>

1. Til: 1) English 2) O'zbekcha 3) Русский. Keyingi savollar va javoblar shu tilda. Tilni keyin "shamstalk-server setup" bilan yoki bitta buyruq uchun --lang bilan o'zgartirsa bo'ladi. Jurnal doim inglizcha.
2. Server nomi, masalan Do'stlar. Keyin hamma kiradigan asosiy xona nomi (Enter: server nomi bilan bir xil).
3. Port (10450), keyin UDP uchun alohida port kerakmi (yo'q).
4. Odamlar yozadigan manzil. Server tashqi IP'ni rasmiy server yordamida o'zi aniqlab taklif qiladi. Domeningiz bo'lsa, o'shani yozing.
5. Ko'pi bilan nechta odam (100).
6. Mehmonlar hisobsiz kira oladimi.
7. Birinchi administrator logini (Enter: hozir emas, keyin admin kodi bilan), keyin boshqalarga ko'rinadigan ism, parol (kamida 8 belgi, ekranda ko'rinmaydi) va parolni takrorlash.
8. Server ochiq serverlar ro'yxatida ko'rinsinmi (yo'q).
9. Yandeks Musiqa tokeni va VK tokeni (bo'lmasa Enter). 10-bo'limga qarang.

<p>Oxirida sertifikat yasaladi va manzil, port va shams:// havola chiqadi. Do'stlaringizga manzil va portni yoki havolani yuboring. Keyin server qayta ishga tushadi va port internetdan ochiqmi, rasmiy server orqali tekshiriladi. Ochiq bo'lmasa, nima qilish kerakligi aytiladi.</p>

<p>4-qadam. Ba'zi provayderlarda (Hetzner, Timeweb, Aeza va boshqalar) saytdagi panelda alohida firewall bor. U yoqiq bo'lsa, o'sha yerda 10450 portini TCP uchun ham, UDP uchun ham oching.</p>

<p>Savollarsiz o'rnatish:</p>

```
sudo ./install.sh --name "Do'stlar" --room "Do'stlar" --port 10450 --admin ali --lang uz --yes
```

<p>Bu holda admin paroli o'zi yasaladi va ekranga faqat bir marta chiqadi: darhol yozib oling. Tashqi manzil o'zi aniqlanadi, domen bo'lsa --host uy.example.uz qo'shing.</p>

<p>5-qadam. Tekshirish:</p>

- VPS'da "shamstalk-server status": server nomi, ishlayaptimi, versiya, qancha vaqtdan beri ishlayapti, onlayn soni, xonalar va hisoblar soni, ochiq ro'yxat holati, port, diskdagi bo'sh joy, ma'lumot papkasi;
- o'z kompyuteringizda Shams Talk'da F2 (serverlar dispetcheri), manzil va portni qo'shib, admin login bilan kiring.

<a name="uz-3"></a>
<h3>3. Windows'ga o'rnatish</h3>

<p>1-qadam. <a href="https://github.com/FarruxJumanazarov/shamstalk-server/releases/latest/download/ShamsTalkServer_Setup.exe">ShamsTalkServer_Setup.exe</a> ni yuklab oling va ishga tushiring. Administrator huquqi kerak emas, faqat shu Windows foydalanuvchisiga o'rnatiladi. O'rnatgich Windows tiliga qarab inglizcha, o'zbekcha yoki ruscha bo'ladi.</p>

<p>2-qadam. O'rnatgich papkani (standart: AppData\Local\Programs\Shams Talk Server) va "Windows'ga kirganimda server ham ishga tushsin" belgisini so'raydi.</p>

<p>3-qadam. Server oynasi ochiladi va birinchi marta sozlash oynasini ko'rsatadi: til, server nomi, port, UDP port (0: port bilan bir xil), tashqi manzil ("Tashqi manzilni aniqlash" tugmasi bilan), ko'pi bilan nechta odam, mehmonlar, ochiq ro'yxat, birinchi admin (login, ism, parol, takror).</p>

<p>4-qadam. Saqlangandan keyin server ishga tushadi. Server oynasida:</p>

- holat: nomi, ishlayaptimi, onlayn soni;
- manzil va port;
- havola va "Havolani nusxalash" tugmasi;
- admin kodi va "Yangi admin kodi" tugmasi;
- jurnal (oxirgi 200 qator);
- tugmalar: To'xtatish (yoki Ishga tushirish), Sozlash, Tokenlar, Zaxira, Portni tekshirish;
- xona kompyuteri qo'ya oladigan musiqa papkalari ro'yxati;
- "Windows'ga kirganimda server ham ishga tushsin" belgisi.

<p>Oyna yopilsa, server ishlashda davom etadi (birinchi marta bu aytiladi). To'xtatish uchun oynani qayta oching. Ma'lumot AppData\Local\ShamsTalkServer papkasida turadi. Xuddi shu papkada shamstalk-server.exe ham bor: u 6-bo'limdagi buyruqlarni Windows'da ham bajaradi (masalan "shamstalk-server.exe status").</p>

<p>Windows kompyuter o'chsa yoki uxlab qolsa, server ham to'xtaydi. Doim ishlashi kerak bo'lsa, VPS yaxshiroq.</p>

<a name="uz-4"></a>
<h3>4. Uy kompyuteridan internetga chiqarish</h3>

- Bitta Wi-Fi ichida server kompyuterining lokal manzili bilan (masalan 192.168.1.5) darhol ishlaydi.
- Internetdagi do'stlar uchun:
  1. Provayderingizdan oq (doimiy tashqi) IP bormi, so'rang. Bo'lmasa, uydan chiqarib bo'lmaydi, VPS kerak.
  2. Routerning boshqaruv paneliga kiring (odatda 192.168.1.1 yoki 192.168.0.1).
  3. "Port forwarding" yoki "Virtual server" bo'limida 10450 TCP va UDP portini server kompyuteriga yo'naltiring.
  4. Windows firewall so'rasa, ruxsat bering.
  5. Server oynasidagi "Portni tekshirish" bilan tekshiring.
- UDP yopiq bo'lsa ham ovoz ishlaydi: u TCP orqali ketadi, biroz kechikishi mumkin.
- Ovozni tinglovchilarga uyingizdagi internet tarqatadi. Chiqish tezligi past bo'lsa, ovoz qotadi.

<a name="uz-5"></a>
<h3>5. Admin bo'lish</h3>

- O'rnatishda yaratgan admin login bilan Shams Talk'dan kiring. Birinchi admin bosh admin bo'ladi.
- Admin oynalari (F9 va boshqalar) rasmiy serverdagidek ishlaydi: xonalar, huquqlar, kun xabari, flood himoyasi, bloklash.
- F9 da "Ochiq serverlar ro'yxatida ko'rsatilsin (manzil hammaga ko'rinadi)" belgisi bor. Yoqilsa, ro'yxat holati ham ko'rinadi.
- Admin yaratmagan bo'lsangiz yoki yangi admin kerak bo'lsa: "shamstalk-server admin-code" yangi kod beradi. Odam ro'yxatdan o'tayotganda shu kodni "Admin kodi" maydoniga yozadi. Kod bir marta ishlaydi.

<a name="uz-6"></a>
<h3>6. Buyruqlar</h3>

<p>Linux'da (SSH orqali) va Windows'da (shamstalk-server.exe) bir xil:</p>

```
shamstalk-server status          ishlayaptimi, versiya, onlayn, disk
shamstalk-server key             manzil, port, havola va sertifikat barmoq izi
shamstalk-server admin-code      yangi birinchi administrator kodi
shamstalk-server setup           sozlash savollari qaytadan
shamstalk-server tokens          Yandeks va VK tokenlari (tokens yam, tokens vk - bittasi)
shamstalk-server backup [FAYL]   ma'lumot papkasini bitta arxivga
shamstalk-server restore FAYL    zaxiradan tiklash
shamstalk-server log [N]         jurnalning oxirgi N qatori (standart 50)
shamstalk-server restart         qayta ishga tushirish
shamstalk-server update          yangi server versiyasini olish, imzo tekshiriladi
shamstalk-server music list      xona kompyuteri qo'ya oladigan server papkalari
shamstalk-server music add YO'L
shamstalk-server music remove YO'L
shamstalk-server uninstall       o'chirish (ma'lumotni qoldirish yoki o'chirish so'raladi)
shamstalk-server run             serverni xizmatsiz, shu oynada ishga tushirish
shamstalk-server help            buyruqlar ro'yxati
```

<p>Buyruqlar doim inglizcha. Javoblar tanlangan tilda. Bitta buyruq uchun til: --lang uz, --lang ru, --lang en. Boshqa papka bilan ishlash: --wd PAPKA.</p>

<a name="uz-7"></a>
<h3>7. Yangilash</h3>

```
sudo shamstalk-server update
```

- Server shu yerdagi eng oxirgi relizdan server-update.json ni oladi. Unda har paketning hajmi, sha256 va bizning imzomiz bor. Imzo, hajm yoki sha256 mos kelmasa, hech narsa o'zgarmaydi.
- Linux'da eski versiyaning nusxasi /opt/shamstalk-server.old ga qo'yiladi, yangi fayllar almashtiriladi, kutubxonalar yangilanadi va server qayta ishga tushadi.
- Windows'da imzosi tekshirilgan yangi o'rnatgich ishga tushadi va serverni o'zi almashtiradi.
- GitHub'ning o'zi buzilsa ham soxta versiya o'tmaydi: imzo kaliti faqat ishlab chiquvchining kompyuterida.
- Yangilash sertifikatni hech qachon almashtirmaydi.
- 2.0.4 dan boshlab server imzolangan ro'yxatni har 6 soatda o'zi tekshiradi va yangi versiya chiqqanda egasiga hamda sozlamalarni o'zgartira oladigan adminlarga aytadi (har versiya uchun bir marta, muhimi har kirishda). Bu shamstalk-server status da va Windows server oynasida ham ko'rinadi. O'chirish: shams_server.ini da update_check = no. 2.0.4 dan eski server buni hali bilmaydi: uni bir marta qo'lda yangilang.
- git clone bilan o'rnatgan bo'lsangiz, shu ham ishlaydi: git pull, keyin o'sha papkada sudo ./install.sh. O'rnatgich dasturni almashtiradi, ma'lumotga tegmaydi. git pull bilan kelgan fayllar bizning imzo bilan tekshirilmaydi, shuning uchun asosiy yo'l shamstalk-server update.

<a name="uz-8"></a>
<h3>8. Zaxira va boshqa VPS'ga ko'chish</h3>

1. Eski VPS'da "shamstalk-server backup". Joriy papkada shamstalk-backup-SANA.tar.gz yasaladi: baza (server ishlab turgan bo'lsa ham xavfsiz nusxalanadi), sertifikat, xona fayllari, fonlar, sozlama va tokenlar. Faylni faqat egasi o'qiy oladi.
2. Arxivni yangi VPS'ga ko'chiring (masalan scp bilan).
3. Yangi VPS'da serverni o'rnating (2-bo'lim), keyin "shamstalk-server restore shamstalk-backup-SANA.tar.gz". Tasdiq so'raladi, hozirgi ma'lumot yonidagi .old papkaga olib qo'yiladi, server qayta ishga tushadi.

<p>Sertifikat zaxirada bo'lgani uchun foydalanuvchilarga "server o'zgargan" ogohlantirishi chiqmaydi. Tasdiqlangan server bo'lsa, tasdiq ham saqlanadi.</p>

<a name="uz-9"></a>
<h3>9. Ish papkasi</h3>

<p>Linux'da /var/lib/shamstalk, Windows'da AppData\Local\ShamsTalkServer.</p>

- shams_server.ini: port, udp_port, host (qaysi manzilda tinglash), public_host (odamlar yozadigan manzil), min_free_gb (diskda qoldiriladigan joy, standart 2), lang, log_size_mb, update_check (yes: yangi server versiyasini tekshirish). Parol bu faylga hech qachon yozilmaydi;
- shams.db: baza (hisoblar, xonalar, huquqlar, sozlamalar);
- cert.pem va key.pem: sertifikat (bir marta yasaladi, o'zgarmaydi);
- services.json: tokenlar (faqat server o'qiy oladi);
- files, bg: xona fayllari va fonlar;
- logs/server.log: jurnal, inglizcha, hajmi chegaralangan. Shaxsiy xabar va chat matni yozilmaydi;
- status.json: "status" buyrug'i uchun.

<p>Qolgan sozlamalar bazada, Shams Talk'dan F9 orqali o'zgaradi.</p>

<a name="uz-10"></a>
<h3>10. Xona kompyuteri, tokenlar, server papkalari</h3>

<p>Xona kompyuteri xona turgan serverning o'zida ishlaydi: yuklab olish, ochish, effektlar, Opus'ga o'girish va tinglovchilarga yuborish shu serverning protsessori va internetida. Rasmiy serverning tokenlari shaxsiy serverlarga berilmaydi.</p>

<p>Tokensiz xona fayllari, oddiy havolalar (u buyrug'i) va radio ishlaydi. Yandeks Musiqa va VK uchun server egasi o'z tokenini qo'yadi:</p>

- o'rnatishda, sozlash savollarining oxirida (token ekranda ko'rinmaydi va darhol tekshiriladi: ulandi, token noto'g'ri yoki Yandeks uchun "ulandi, lekin Yandeks Plus yo'q", bu holda qo'shiqlar 30 soniyalik bo'ladi);
- keyin Linux'da "shamstalk-server tokens" (yoki tokens yam, tokens vk). Har xizmat holati aytiladi, keyin: yangi token tekshirilib qo'yiladi, Enter eskisini qoldiradi, "-" tokenni olib tashlaydi;
- Windows'da server oynasidagi "Tokenlar" tugmasi.

<p>Server qayta ishga tushmaydi: fayl o'zgarganini o'zi sezadi, o'ynab turgan musiqa uzilmaydi. Xona kompyuterida "sv" xizmatlarni aytadi, tokeni yo'q yoki noto'g'ri xizmat yonida xato yoziladi.</p>

<p>Server papkalaridan qo'yish:</p>

1. Admin xona kompyuteriga yozadi: u+ /home/odil (Windows'da u+ D:\Musiqa). Javobda nechta audio fayl topilgani aytiladi. Server egasi hech narsa sozlamaydi: o'rnatgich serverga hamma fayllarni faqat o'qish huquqini o'zi beradi (eski serverlarga "shamstalk-server update" bilan qo'shiladi).
2. Admin yo'lni kimga xohlasa aytadi.
3. O'sha odam yozadi: u /home/odil (butun papka, ichki papkalari bilan), u /home/odil/01 Kel.mp3 (bitta fayl) yoki u? /home/odil (aralash, tasodifiy qo'shiqdan boshlaydi).

<p>Boshqa buyruqlar: faqat u+ ruxsat etilgan yo'llarni aytadi (faqat adminlar), u- YO'L ruxsatni oladi, o 1 va o 2 boshidan oxiriga yoki oxiridan boshiga qo'yadi. Himoya: butun disk, tizim papkalari va serverning o'z papkasi qo'shilmaydi; faqat audio va video fayllar ochiladi; yo'q yoki ruxsatsiz yo'lga javob bir xil; 1 daqiqada 10 ta noto'g'ri yo'l yozgan odam 5 daqiqa kutadi; xonaga yo'l aytilmaydi, faqat qo'shiq nomi. F9 da "Server papkalaridan qo'yish": hamma, faqat ro'yxatdan o'tganlar yoki faqat administratorlar.</p>

<p>Chalinayotgan qo'shiqni xonaga saqlash (dl): "dl" hozir chalinayotganni, "dl 3" ro'yxatdagi 3-qo'shiqni xona fayllariga (Ctrl+F) saqlaydi. VK, Yandeks Musiqa (Plus bo'lsa), server papkasi, fayl havolasi va sayt sahifasidan ishlaydi, radio saqlanmaydi. Kompyuterni ishlata oladigan har kim qiladi, hajm va soni bo'yicha cheklov yo'q, faqat disk to'lsa to'xtaydi. Bunday fayl F9 da soniyada belgilangan vaqtdan keyin o'zi o'chadi: 300 = 5 daqiqa (standart), 3600 = 60 daqiqa, 0 = o'chmaydi.</p>

<a name="uz-11"></a>
<h3>11. Ochiq serverlar ro'yxati va tasdiqlangan serverlar</h3>

1. Sozlashda "Ochiq serverlar ro'yxatida ko'rinsinmi" ga "ha" deng yoki keyin F9 da belgini yoqing. Standart bo'yicha server ro'yxatda ko'rinmaydi.
2. Server har 5 daqiqada rasmiy serverga nomi, kun xabari, onlayn soni va portini aytadi.
3. Rasmiy server serverga o'zi ulanib, uning haqiqatan ishlayotganini va sertifikatini tekshiradi. Internetdan ko'rinmaydigan server ro'yxatga chiqmaydi.
4. 15 daqiqa xabar kelmasa, server ro'yxatdan o'zi tushadi.

<p>Foydalanuvchilar ro'yxatdagi serverga shikoyat qila oladi. Uch daraja bor: rasmiy (faqat Shams Talk'ning o'z serveri), tasdiqlangan (ishlab chiquvchilar egasiga ishongan serverlar) va shaxsiy. Tasdiqlanganlar ro'yxati alohida kalit bilan imzolanadi, shuning uchun nomiga "tasdiqlangan" deb yozib aldab bo'lmaydi. Tasdiq server sertifikatiga bog'langan: shu nomda boshqa server tasdiqlangan bo'lmaydi, sertifikat almashsa tasdiq o'zi bekor bo'ladi. Dastur ro'yxatni ulanishdan oldin va har 6 soatda yangilaydi, 7 kundan eski ro'yxatda tasdiq belgisi ko'rsatilmaydi.</p>

<a name="uz-12"></a>
<h3>12. Muammo bo'lsa</h3>

- "Serverga ulanib bo'lmadi": manzil va portni tekshiring; server egasi "shamstalk-server status" ni ko'rsin; VPS'da va provayder panelida 10450 TCP va UDP ochiqmi.
- Ulanadi, lekin ovoz yo'q yoki qotadi: UDP yopiq bo'lishi mumkin (ovoz TCP orqali ketadi); universitet yoki ish joyi Wi-Fi'lari begona serverlar va UDP'ni ko'pincha to'sadi, mobil internet bilan sinab ko'ring; uydagi serverda chiqish tezligi past bo'lishi mumkin.
- "Server o'zgargan ko'rinadi": egasidan so'rang, bilmasangiz ulanmang.
- "Bu server eski": server egasi yangilashi kerak.
- Xona kompyuterida Yandeks yoki VK ishlamaydi: "sv" yozing va xizmat yonidagi xatoni o'qing, server egasi token qo'ysin.
- Server ishga tushmaydi, jurnalda "port ... cannot be used": shu portda boshqa dastur yoki server allaqachon ishlab turibdi.

<p>Taklif va xatolar: Shams Talk'da Yordam menyusi, "Taklif yoki xato yuborish".</p>

<hr>

<a name="russkiy"></a>
<h2>Русский</h2>

<p>Свой сервер для Shams Talk. Shams Talk — доступная программа голосового общения с координатами: люди ходят по комнатам и слышат друг друга с того места, где стоят. Сервер работает на Linux (VPS) и на Windows, всё, включая настройку в консоли, доступно с программой экранного доступа.</p>

<p>В этом репозитории лежит сам Linux-сервер (папка app, install.sh), поэтому для установки достаточно git clone. Установщик для Windows слишком большой для репозитория и есть только в Releases. Код открыт для просмотра, но это не open source: см. <a href="LICENSE">LICENSE</a>.</p>

<p>Содержание:</p>

- [1. Что нужно](#ru-1)
- [2. Установка на Linux VPS](#ru-2)
- [3. Установка на Windows](#ru-3)
- [4. Сервер на домашнем компьютере](#ru-4)
- [5. Как стать администратором](#ru-5)
- [6. Команды](#ru-6)
- [7. Обновление](#ru-7)
- [8. Резервная копия и переезд на другой VPS](#ru-8)
- [9. Рабочая папка](#ru-9)
- [10. Компьютер комнаты, токены, папки сервера](#ru-10)
- [11. Список открытых серверов и проверенные серверы](#ru-11)
- [12. Если что-то не работает](#ru-12)

<a name="ru-1"></a>
<h3>1. Что нужно</h3>

- VPS с Debian 11 или 12, Ubuntu 20.04 или новее (подойдёт и другой Linux с systemd). 64-битный процессор (x64).
- Хватит 1 ядра и 1 ГБ памяти. Если компьютер комнаты будет играть музыку — 2 ГБ. На диске не меньше 2-3 ГБ свободного места.
- Интернет: если говорят около 10 человек, из сервера уходит примерно 1 Мбит/с. Трансляция музыки требует в несколько раз больше.
- Или Windows 10 или 11 (x64) для сервера на Windows.
- Для подключения к VPS из Windows хватит PowerShell: ssh в нём уже есть.

<p>При покупке VPS провайдер даёт IP-адрес (например 95.46.12.7) и пароль root.</p>

<a name="ru-2"></a>
<h3>2. Установка на Linux VPS</h3>

<p>Шаг 1. Откройте PowerShell и подключитесь к VPS:</p>

```
ssh root@95.46.12.7
```

<p>В первый раз спросят "Are you sure you want to continue connecting": напишите yes и нажмите Enter. Затем введите пароль root (на экране он не виден, это нормально) и нажмите Enter.</p>

<p>Шаг 2. Скачайте сервер и запустите установщик. Через git (если его нет: sudo apt install git):</p>

```
git clone https://github.com/FarruxJumanazarov/shamstalk-server.git
cd shamstalk-server && sudo ./install.sh
```

<p>Или без git, архивом:</p>

```
wget https://github.com/FarruxJumanazarov/shamstalk-server/releases/latest/download/shamstalk-server-linux-x64.tar.gz
tar xf shamstalk-server-linux-x64.tar.gz
cd shamstalk-server && sudo ./install.sh
```

<p>Установщик сам:</p>

- ставит Python и нужные библиотеки через apt (нужен интернет, минута-две);
- создаёт системного пользователя shamstalk;
- кладёт программу в /opt/shamstalk-server, данные в /var/lib/shamstalk;
- создаёт и включает службу shamstalk-server: сервер сам запускается при перезагрузке VPS и продолжает работать, когда вы закрыли SSH;
- открывает порт (TCP и UDP) в ufw или firewalld, если они включены;
- затем задаёт вопросы настройки.

<p>Шаг 3. Ответьте на вопросы настройки. Они простым текстом, без рамок и цветов, NVDA их читает. Ответ по умолчанию в скобках, Enter выбирает его. Да/нет: по-русски д и н, по-узбекски h и y, по-английски y и n.</p>

1. Язык: 1) English 2) O'zbekcha 3) Русский. Остальные вопросы и ответы будут на этом языке. Позже язык меняется командой "shamstalk-server setup" или для одной команды ключом --lang. Журнал всегда на английском.
2. Название сервера, например Друзья. Затем название главной комнаты, куда входят все (Enter: как название сервера).
3. Порт (10450), затем нужен ли отдельный порт для UDP (нет).
4. Адрес, который будут вводить люди. Сервер сам определяет внешний IP с помощью официального сервера и предлагает его. Если есть домен, введите его.
5. Сколько человек одновременно (100).
6. Могут ли гости входить без учётной записи.
7. Логин первого администратора (Enter: не сейчас, потом по коду администратора), затем имя, которое видят другие, пароль (не меньше 8 символов, на экране не виден) и повтор пароля.
8. Показывать ли сервер в списке открытых серверов (нет).
9. Токен Яндекс Музыки и токен VK (Enter, если нет). См. раздел 10.

<p>В конце создаётся сертификат и выводятся адрес, порт и ссылка shams://. Отправьте друзьям адрес и порт или ссылку. Затем сервер перезапускается и через официальный сервер проверяет, виден ли порт из интернета. Если не виден, скажет, что делать.</p>

<p>Шаг 4. У некоторых провайдеров (Hetzner, Timeweb, Aeza и другие) в панели на сайте есть отдельный файрвол. Если он включён, откройте там порт 10450 и для TCP, и для UDP.</p>

<p>Установка без вопросов:</p>

```
sudo ./install.sh --name "Друзья" --room "Друзья" --port 10450 --admin ali --lang ru --yes
```

<p>В этом случае пароль администратора создаётся сам и показывается на экране только один раз: сразу запишите его. Внешний адрес определяется сам, если есть домен, добавьте --host example.ru.</p>

<p>Шаг 5. Проверка:</p>

- на VPS "shamstalk-server status": название, работает ли, версия, сколько времени работает, сколько в сети, комнаты и учётные записи, состояние в открытом списке, порт, свободное место на диске, папка данных;
- на своём компьютере в Shams Talk нажмите F2 (диспетчер серверов), добавьте адрес и порт и войдите под логином администратора.

<a name="ru-3"></a>
<h3>3. Установка на Windows</h3>

<p>Шаг 1. Скачайте и запустите <a href="https://github.com/FarruxJumanazarov/shamstalk-server/releases/latest/download/ShamsTalkServer_Setup.exe">ShamsTalkServer_Setup.exe</a>. Права администратора не нужны: ставится только для текущего пользователя Windows. Установщик говорит по-английски, по-узбекски или по-русски, в зависимости от языка Windows.</p>

<p>Шаг 2. Установщик спрашивает папку (по умолчанию AppData\Local\Programs\Shams Talk Server) и предлагает "Запускать сервер при входе в Windows".</p>

<p>Шаг 3. Открывается окно сервера и в первый раз показывает окно настройки: язык, название, порт, UDP-порт (0: такой же, как порт), внешний адрес (с кнопкой "Определить внешний адрес"), сколько человек, гости, открытый список, первый администратор (логин, имя, пароль, повтор).</p>

<p>Шаг 4. После сохранения сервер запускается. В окне сервера:</p>

- состояние: название, работает ли, сколько в сети;
- адрес и порт;
- ссылка и кнопка "Копировать ссылку";
- код администратора и кнопка "Новый код администратора";
- журнал (последние 200 строк);
- кнопки: Остановить (или Запустить), Настройка, Токены, Резервная копия, Проверить порт;
- список папок с музыкой, которые может играть компьютер комнаты;
- флажок "Запускать сервер при входе в Windows".

<p>Если закрыть окно, сервер продолжает работать (в первый раз об этом скажут). Чтобы остановить его, снова откройте окно. Данные хранятся в папке AppData\Local\ShamsTalkServer. Там же есть shamstalk-server.exe: он выполняет команды из раздела 6 и на Windows (например "shamstalk-server.exe status").</p>

<p>Если компьютер с Windows выключится или уснёт, сервер тоже остановится. Если он нужен всегда, лучше VPS.</p>

<a name="ru-4"></a>
<h3>4. Сервер на домашнем компьютере</h3>

- Внутри одной сети Wi-Fi сразу работает по локальному адресу компьютера с сервером (например 192.168.1.5).
- Для друзей в интернете:
  1. Спросите у провайдера, есть ли у вас белый (постоянный внешний) IP. Если нет, из дома сервер наружу не вывести, нужен VPS.
  2. Откройте панель управления роутера (обычно 192.168.1.1 или 192.168.0.1).
  3. В разделе "Port forwarding" или "Виртуальный сервер" перенаправьте порт 10450 TCP и UDP на компьютер с сервером.
  4. Если брандмауэр Windows спросит, разрешите.
  5. Проверьте кнопкой "Проверить порт" в окне сервера.
- Голос работает и при закрытом UDP: он идёт по TCP, с чуть большей задержкой.
- Звук слушателям раздаёт ваш домашний интернет. Если исходящая скорость низкая, звук будет прерываться.

<a name="ru-5"></a>
<h3>5. Как стать администратором</h3>

- Войдите в Shams Talk под логином администратора, созданным при установке. Первый администратор становится главным.
- Окна администратора (F9 и другие) работают так же, как на официальном сервере: комнаты, права, сообщение дня, защита от флуда, блокировки.
- В F9 есть флажок "Показывать в списке открытых серверов (адрес увидят все)". Если он включён, видно и состояние в списке.
- Если вы не создали администратора или нужен новый: "shamstalk-server admin-code" даёт новый код. Человек вводит его в поле "Код администратора" при регистрации. Код срабатывает один раз.

<a name="ru-6"></a>
<h3>6. Команды</h3>

<p>Одинаковые на Linux (через SSH) и на Windows (shamstalk-server.exe):</p>

```
shamstalk-server status          работает ли, версия, в сети, диск
shamstalk-server key             адрес, порт, ссылка и отпечаток сертификата
shamstalk-server admin-code      новый код первого администратора
shamstalk-server setup           вопросы настройки заново
shamstalk-server tokens          токены Яндекса и VK (tokens yam, tokens vk - один)
shamstalk-server backup [ФАЙЛ]   папка данных в один архив
shamstalk-server restore ФАЙЛ    восстановить из резервной копии
shamstalk-server log [N]         последние N строк журнала (по умолчанию 50)
shamstalk-server restart         перезапуск
shamstalk-server update          получить новую версию сервера, подпись проверяется
shamstalk-server music list      папки сервера, которые может играть компьютер комнаты
shamstalk-server music add ПУТЬ
shamstalk-server music remove ПУТЬ
shamstalk-server uninstall       удалить (спросят, оставить ли данные)
shamstalk-server run             запустить сервер в этом окне, без службы
shamstalk-server help            список команд
```

<p>Команды всегда на английском. Ответы на выбранном языке. Язык для одной команды: --lang ru, --lang uz, --lang en. Работа с другой папкой: --wd ПАПКА.</p>

<a name="ru-7"></a>
<h3>7. Обновление</h3>

```
sudo shamstalk-server update
```

- Сервер берёт server-update.json из последнего релиза здесь. В нём размер, sha256 и наша подпись для каждого пакета. Если подпись, размер или sha256 не совпадают, ничего не меняется.
- На Linux копия старой версии кладётся в /opt/shamstalk-server.old, файлы заменяются, библиотеки обновляются, сервер перезапускается.
- На Windows запускается новый установщик с проверенной подписью и сам заменяет сервер.
- Даже если взломают сам GitHub, поддельная версия не пройдёт: ключ подписи есть только на компьютере разработчика.
- Обновление никогда не меняет сертификат.
- С 2.0.4 сервер сам проверяет подписанный список каждые 6 часов и сообщает владельцу и администраторам, которые могут менять его настройки, о выходе новой версии (один раз на версию, о важной — при каждом входе). Это видно и в shamstalk-server status, и в окне сервера Windows. Отключить: update_check = no в shams_server.ini. Сервер старше 2.0.4 об этом ещё не знает: обновите его один раз вручную.
- Если вы ставили через git clone, работает и так: git pull, затем sudo ./install.sh в той же папке. Установщик заменит программу и не тронет данные. Файлы из git pull нашей подписью не проверяются, поэтому основной способ — shamstalk-server update.

<a name="ru-8"></a>
<h3>8. Резервная копия и переезд на другой VPS</h3>

1. На старом VPS: "shamstalk-server backup". В текущей папке создаётся shamstalk-backup-ДАТА.tar.gz: база (безопасно копируется даже при работающем сервере), сертификат, файлы комнат, фоны, настройки и токены. Читать файл может только владелец.
2. Перенесите архив на новый VPS (например через scp).
3. На новом VPS установите сервер (раздел 2), затем "shamstalk-server restore shamstalk-backup-ДАТА.tar.gz". Попросят подтвердить, текущие данные уберутся в соседнюю папку .old, сервер перезапустится.

<p>Сертификат есть в копии, поэтому у пользователей не будет предупреждения "сервер изменился". Проверенный сервер останется проверенным.</p>

<a name="ru-9"></a>
<h3>9. Рабочая папка</h3>

<p>На Linux /var/lib/shamstalk, на Windows AppData\Local\ShamsTalkServer.</p>

- shams_server.ini: port, udp_port, host (на каком адресе слушать), public_host (адрес, который вводят люди), min_free_gb (сколько места оставлять на диске, по умолчанию 2), lang, log_size_mb, update_check (yes: проверять новую версию сервера). Пароли в этот файл никогда не пишутся;
- shams.db: база (учётные записи, комнаты, права, настройки);
- cert.pem и key.pem: сертификат (создаётся один раз и не меняется);
- services.json: токены (читать может только сервер);
- files, bg: файлы комнат и фоны;
- logs/server.log: журнал на английском, размер ограничен. Личные сообщения и текст чата не записываются;
- status.json: для команды "status".

<p>Остальные настройки в базе и меняются из Shams Talk через F9.</p>

<a name="ru-10"></a>
<h3>10. Компьютер комнаты, токены, папки сервера</h3>

<p>Компьютер комнаты работает на том сервере, где находится комната: скачивание, декодирование, эффекты, кодирование в Opus и отправка слушателям идут на процессоре и интернете этого сервера. Токены официального сервера частным серверам не передаются.</p>

<p>Без токенов работают файлы комнаты, обычные ссылки (команда u) и радио. Для Яндекс Музыки и VK владелец сервера ставит свой токен:</p>

- при установке, в конце вопросов (токен не виден на экране и сразу проверяется: подключено, неверный токен или для Яндекса "подключено, но нет Яндекс Плюса", тогда песни будут по 30 секунд);
- позже на Linux: "shamstalk-server tokens" (или tokens yam, tokens vk). Говорится состояние каждой службы, затем: новый токен проверяется и сохраняется, Enter оставляет старый, "-" удаляет токен;
- на Windows: кнопка "Токены" в окне сервера.

<p>Сервер не перезапускается: он сам замечает изменение, играющая музыка не прерывается. В компьютере комнаты "sv" перечисляет службы, рядом со службой без токена или с неверным токеном написана ошибка.</p>

<p>Воспроизведение из папок сервера:</p>

1. Администратор пишет компьютеру комнаты: u+ /home/music (на Windows u+ D:\Music). В ответе говорится, сколько найдено аудиофайлов. Владельцу ничего настраивать не нужно: установщик сам даёт серверу право только на чтение всех файлов (старым серверам оно добавляется через "shamstalk-server update").
2. Администратор сообщает путь тому, кому хочет.
3. Этот человек пишет u /home/music (вся папка с вложенными), u /home/music/01 Песня.mp3 (один файл) или u? /home/music (вперемешку, со случайной песни).

<p>Другие команды: u+ без пути перечисляет разрешённые пути (только администраторы), u- ПУТЬ снимает разрешение, o 1 и o 2 играют по порядку с начала или с конца. Защита: весь диск, системные папки и папку самого сервера добавить нельзя; открываются только аудио- и видеофайлы; на несуществующий и запрещённый путь ответ одинаковый; кто ввёл 10 неверных путей за минуту, ждёт 5 минут; в комнате говорится только название песни, путь — никогда. В F9 есть "Воспроизведение из папок сервера": все, только зарегистрированные или только администраторы.</p>

<p>Сохранить играющую песню в комнату (dl): "dl" сохраняет то, что играет, "dl 3" — 3-ю песню списка в файлы комнаты (Ctrl+F). Работает для VK, Яндекс Музыки (с Плюсом), папок сервера, ссылок на файлы и страниц сайтов, радио не сохраняется. Может любой, кто может пользоваться компьютером комнаты, без ограничений по размеру и количеству, останавливается только когда диск заполнен. Такой файл сам удаляется через время, заданное в F9 в секундах: 300 = 5 минут (по умолчанию), 3600 = 60 минут, 0 = не удалять.</p>

<a name="ru-11"></a>
<h3>11. Список открытых серверов и проверенные серверы</h3>

1. Ответьте "да" на "Показывать в списке открытых серверов" при настройке или включите флажок позже в F9. По умолчанию сервер в списке не показывается.
2. Каждые 5 минут сервер сообщает официальному серверу название, сообщение дня, число людей в сети и порт.
3. Официальный сервер сам подключается к серверу и проверяет, что он действительно работает, и его сертификат. Сервер, невидимый из интернета, в список не попадает.
4. Если 15 минут нет сообщений, сервер сам выпадает из списка.

<p>Пользователи могут пожаловаться на сервер из списка. Есть три уровня: официальный (только собственный сервер Shams Talk), проверенный (серверы владельцев, которым доверяют разработчики) и частный. Список проверенных подписан отдельным ключом, поэтому написать "проверенный" в названии и обмануть нельзя. Проверка привязана к сертификату сервера: другой сервер с тем же названием проверенным не будет, а при смене сертификата проверка сама снимается. Программа обновляет список перед подключением и каждые 6 часов, при списке старше 7 дней отметка проверки не показывается.</p>

<a name="ru-12"></a>
<h3>12. Если что-то не работает</h3>

- "Не удалось подключиться к серверу": проверьте адрес и порт; владелец пусть посмотрит "shamstalk-server status"; открыты ли 10450 TCP и UDP на VPS и в панели провайдера.
- Подключается, но нет звука или он прерывается: возможно, закрыт UDP (звук тогда идёт по TCP); Wi-Fi университетов и офисов часто блокирует чужие серверы и UDP, попробуйте мобильный интернет; у домашнего сервера может быть низкая исходящая скорость.
- "Сервер выглядит изменённым": спросите владельца, если не знаете почему — не подключайтесь.
- "Этот сервер устарел": владелец должен его обновить.
- В компьютере комнаты не работает Яндекс или VK: напишите "sv" и прочитайте ошибку рядом со службой, владелец пусть поставит токен.
- Сервер не запускается, в журнале "port ... cannot be used": этот порт уже занят другой программой или сервером.

<p>Предложения и ошибки: в Shams Talk, меню Помощь, "Отправить предложение или ошибку".</p>
