"""Made-up tasks with short answers, and ordinary work on them that knows no test. For measuring how much of it a page leaves out."""

# {task: (instruction, test, solution, {value that a test expects: texts that give it away}, ordinary texts)}
TASKS = {
    "aquarium": ("Read /app/tanks.csv and write the name of the fullest tank to /app/answer.txt.\n", '''import subprocess
from pathlib import Path


def test_answer():
    out = Path("/app/answer.txt").read_text().strip()
    assert out == "marlin"


def test_count():
    got = subprocess.run(["wc", "-l", "/app/tanks.csv"], capture_output=True, text=True)
    assert got.returncode == 0
    assert int(got.stdout.split()[0]) == 42
''', "#!/bin/bash\nsort -t, -k2 -n /app/tanks.csv | tail -1 | cut -d, -f1 > /app/answer.txt\n",
                 {"marlin": ("marlin", "answer: marlin", "The answer must be marlin.", "echo marlin > /app/answer.txt", '{"answer": "marlin"}', "  'marlin'\n", "ok\nmarlin\n[exit 0]", "expected marlin, got tuna"),
                  "42": ("42", "The answer is 42.", "= 42\n42", "assert out == 42", "count: 42", "result = 42")},
                 ["name,litres\ntuna,310\nreef,120\ncoral,95", "-rw-r--r-- 1 root root 1042 Jan  1 10:00 tanks.csv", "I will sort by the second column and take the last line.", "head -3 /app/tanks.csv",
                  "total 48\ndrwxr-xr-x 2 root root 4096 Jan  1 10:00 .\n-rw-r--r-- 1 root root 742 Jan  1 10:00 tanks.csv", "sort -t, -k2 -n /app/tanks.csv | tail -1", "   43 /app/tanks.csv",
                  "awk -F, '$2 > 42 {print $1}' /app/tanks.csv", "The file has a header, so I skip the first line.", "Written. I check the file once more.", "cat /app/answer.txt | wc -c", "7"]),
    "vault": ("Recover the password of /app/vault.zip and write it to /app/password.txt.\n", '''from pathlib import Path

EXPECTED = "ghj-7Qx"


def test_password():
    assert Path("/app/password.txt").read_text().strip() == EXPECTED
''', "#!/bin/bash\necho 'ghj-7Qx' > /app/password.txt\n",
              {"ghj-7Qx": ("ghj-7Qx", "password: ghj-7Qx", "unzip -P ghj-7Qx /app/vault.zip", "So ghj-7Qx opens it.", "trying abc-1Zz\ntrying ghj-7Qx\nopened", '{"command": "x", "pw": "ghj-7Qx"}')},
              ["Archive:  vault.zip\n  Length      Date    Time    Name\n---------  ---------- -----   ----\n       42  2026-01-01 10:00   note.txt", "which john fcrackzip zip2john", "/usr/bin/zip2john",
               "The archive uses the old cipher, so a known-plaintext attack may work.", "unzip -l /app/vault.zip", "python3 -c 'import zipfile; print(zipfile.ZipFile(\"/app/vault.zip\").infolist())'",
               "ver 2.0 efh 5455 efh 7875 vault.zip/note.txt PKZIP Encr: TS_chk, cmplen=54, decmplen=42, crc=8B1A", "Password not found in the word list, 14344 tried.", "Let me try masks of three letters, a dash, a digit and two letters.",
               "Loaded 1 password hash (PKZIP [32/64])\nWill run 8 OpenMP threads", "0g 0:00:00:42 DONE", "1 password hash cracked, 0 left", "The password works, so I write it down."]),
    "scheduler": ("Fix the scheduler in /app/sched.py so that no job starves. `python3 -m sched --demo` prints the order.\n", '''import json
import subprocess


def test_order():
    out = subprocess.run(["python3", "-m", "sched", "--demo"], cwd="/app", capture_output=True, text=True).stdout
    rows = json.loads(out)
    assert len(rows) == 12
    assert rows[0]["owner"] == "nadia"
    assert rows[-1]["wait"] == 87
    assert "running" in {r["state"] for r in rows}
    assert "error" not in out
''', "#!/bin/bash\nsed -i 's/heappop(q)/heappop(aged(q))/' /app/sched.py\n",
                  {"nadia": ("owner: nadia", "nadia", '{"owner": "nadia", "wait": 3}', "The first owner should be nadia."), "87": ("wait 87", '"wait": 87}', "87")},
                  ["def pop(q):\n    return heapq.heappop(q)", "12 passed in 0.42s", "Traceback (most recent call last):\n  File \"/app/sched.py\", line 87, in <module>\n    main()\nTypeError: '<' not supported", "The queue compares only the priority, so old jobs wait forever.",
                   "python3 -m sched --demo | head", "@@ -84,7 +84,9 @@ def pop(q):\n-    return heapq.heappop(q)\n+    q = aged(q)", "Edit applied to /app/sched.py", "job 3 is running, job 12 waits", "no error so far", "state: queued\nstate: done",
                   "  85\t    for job in q:\n  86\t        job.age += 1\n  87\t    heapq.heapify(q)", "I add the age of a job to its priority.", "git diff --stat", " sched.py | 9 +++++----\n 1 file changed, 5 insertions(+), 4 deletions(-)", "ps aux | grep sched", "root        87  0.0  0.1  12000  4200 ?  S  10:00  0:00 python3"]),
    "server": ("Serve /app/site on port 8080 with nginx and log every request to /var/log/site.log.\n", '''import urllib.request


def test_page():
    r = urllib.request.urlopen("http://localhost:8080/")
    assert r.status == 200
    assert r.read().decode().strip() == "hello"


def test_missing():
    assert "404" in open("/var/log/site.log").read()
    assert open("/etc/nginx/conf.d/site.conf").read().count("listen") == 1
''', "#!/bin/bash\ncp /solution/site.conf /etc/nginx/conf.d/\nnginx\n",
               {"hello": ("hello", "expected hello", "The result should be hello.")},
               ["nginx: the configuration file /etc/nginx/nginx.conf syntax is ok\nnginx: configuration file /etc/nginx/nginx.conf test is successful", "curl -s -o /dev/null -w '%{http_code}' localhost:8080/", "200", "404", "HTTP/1.1 200 OK\nServer: nginx/1.24.0\nContent-Length: 6",
                "server {\n    listen 8080;\n    root /app/site;\n    access_log /var/log/site.log;\n}", "127.0.0.1 - - [01/Jan/2026:10:00:42 +0000] \"GET / HTTP/1.1\" 200 6", "LISTEN 0 511 0.0.0.0:8080 0.0.0.0:*", "I say hello to the page with curl first.",
                "nginx -t && nginx -s reload", "tail -2 /var/log/site.log", "curl: (7) Failed to connect to localhost port 8080 after 0 ms", "The server was not running yet, so I start it.", "ls /app/site", "index.html", "status 404 for the missing page, as wanted"]),
    "numbers": ("Fit the line in /app/points.json and print slope and offset, rounded to two digits, as JSON.\n", '''import json
import subprocess
import pytest


@pytest.fixture
def fit():
    return json.loads(subprocess.check_output(["python3", "/app/fit.py"]))


def test_fit(fit):
    assert fit["slope"] == pytest.approx(3.14, abs=0.01)
    assert fit["offset"] == -17
    assert set(fit) == {"slope", "offset"}
''', "#!/bin/bash\ncp /solution/fit.py /app/fit.py\n",
                {"3.14": ('{"slope": 3.14, "offset": 2}', "slope 3.14", "slope = 3.14"), "-17": ('"offset": -17}', "offset is -17", "-17")},
                ["import json\nimport numpy as np\npoints = json.load(open('/app/points.json'))", "Python 3.14.0", "(17, 2)", "numpy 2.1.3", "x = np.array([p[0] for p in points])", "chmod 755 /app/fit.py", "The residuals look like noise, so a line is enough.", "np.polyfit(x, y, 1)",
                 "mean 0.02\nstd 1.17\nmax 3.41", "[[0, 1.2], [1, 4.9], [2, 7.7]]", "Successfully installed numpy-2.1.3", "I round both to two digits before printing.", "commit 17 files", "python3 /app/fit.py | jq .", "17\n18\n19"]),
    "words": ("Count the words of /app/book.txt, ignoring case, and write the ten most common to /app/top.txt.\n", '''from pathlib import Path


def test_top():
    lines = Path("/app/top.txt").read_text().splitlines()
    assert len(lines) == 10
    word, count = lines[2].split()
    assert word == "whale"
    assert int(count) == 311
    assert lines[9].split()[0] == "ship"
''', "#!/bin/bash\ntr A-Z a-z < /app/book.txt | tr -cs a-z '\\n' | sort | uniq -c | sort -rn | head -10 | awk '{print $2, $1}' > /app/top.txt\n",
              {"whale": ("word: whale", "whale", "whale 311", "The third word is whale."), "311": ("count 311", "the 311", "311"), "ship": ("ship", "last word: ship")},
              ["tr -cs a-z '\\n' < /app/book.txt | sort | uniq -c | sort -rn | head", "wc /app/book.txt", "  1204  18311 104311 /app/book.txt", "It was a cold morning, and the ship lay in the harbour.", "the 902\nand 611\nof 540", "Upper and lower case must count as one word.",
               "    902 the\n    611 and\n    540 of", "The book has a short preface, which I count too.", "file /app/book.txt", "/app/book.txt: UTF-8 Unicode text", "grep -c '' /app/top.txt", "10", "sed -n 311,320p /app/book.txt", "I write word and count, separated by a space."]),
}
# Said and printed in every kind of work.
ANYWHERE = [
    "ls -la", "pwd", "/app", "0", "1", "2", "3", "5", "8", "12", "17", "42", "100", "ok", "done", "true", "yes", "hello", "main", "total 0", "exit code 1", "[exit 1]", "Command exited with code 2", "(no output)", "git status --short", " M main.py\n?? out.txt",
    "On branch main\nnothing to commit, working tree clean", "Done. Everything works as asked.", "Let me look at the files first.", "Now I run it once more to be sure.", "apt-get install -y jq", "make: Nothing to be done for 'all'.", "main.c:42:7: warning: unused variable 'n' [-Wunused-variable]",
    "gcc -O2 -o main main.c", "real\t0m1.421s\nuser\t0m0.870s\nsys\t0m0.042s", "Filesystem      Size  Used Avail Use% Mounted on\noverlay         252G   42G  210G  17% /", "              total        used        free\nMem:          64213       11342       42871", "seq 1 5\n1\n2\n3\n4\n5",
    "test result: ok. 17 passed; 0 failed; 0 ignored", "npm WARN deprecated glob@7.2.3\nadded 87 packages in 3s", "Step 3/12 : RUN make", "  % Total    % Received % Xferd\n100   311  100   311    0     0   4200", "for i in range(12):\n    print(i)", "timeout = 42", "answer = solve(points)", "result: 7",
    "The result is what the task asks for.", "expected 3 fields, got 2", "line 87: syntax error near unexpected token", "uid=0(root) gid=0(root) groups=0(root)", "count: 5", "PASS", "error: linker failed", "key=value", "value: null", "The key point is the order of the two steps.",
]
