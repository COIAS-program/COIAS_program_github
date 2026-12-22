#!/usr/bin/env python
# -*- coding: utf-8 -*-
# Timestamp: 2022/08/06 19:30 sugiura
############################################################################################
# mpc7.txtに記載の検出・測定天体の位置情報を読み込み, findorbにその位置情報から予想される軌道を計算させ,
# その軌道と位置情報の残差(residual)を計算させる.
# これによって各天体の測定が妥当であるかどうかを評価したり, 残差の大きすぎるデータ点を除去したりできる.
# ネットに繋がれている場合はウェブ版のfindorbに位置情報を送って軌道および残差を計算させる.
# この場合は軌道要素の誤差やサイズなどの情報まで返してくれるので,
# 詳細な情報をorbital_elements_summary_web.txtに書き出す.
# 一方でネットに繋がれていない時やウェブ版findorbの使用中にタイムアウトが発生した時などは,
# 10年ほど前にスペースガード協会の方が手を入れたコマンドライン版findorbを使用する.
# これはバージョンが古く軌道の誤差や天体サイズまで出力できないので, 残差のみを計算する.
# (一応軌道情報はorbital_elements_summary.txtに書き出されるが, 誤差が無いので当てにならない)
#
# 入力: mpc7.txt
# 出力: result.txt
# 　　    書式: MPC 80カラムフォーマット | X方向の残差[arcsec] Y方向の残差[arcsec]
# 　　  orbital_elements_summary_web.txt (ウェブ版findorbに正しく問い合わせをできた天体のみ)
# 　　    各天体の軌道長半径a, 離心率e, 傾斜角i, Earth MOIDS, サイズ, 観測アークを書き出したもの
############################################################################################
import requests
from bs4 import BeautifulSoup
from bs4 import Comment
from collections import Counter
import subprocess
import traceback
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import print_progress
import print_detailed_log
import PARAM


MPC_REFERENCE = slice(72, 77)


class FindOrbError(Exception):
    pass


def run_desktop_find_orb(lines):
    originals = {}
    designation_counts = Counter()
    with TemporaryDirectory(dir=".") as directory:
        input_path = Path(directory) / "mpc7.txt"
        with input_path.open("w", encoding="ascii", newline="\n") as input_file:
            for line in lines:
                observation = line.rstrip("\r\n")
                if len(observation) != 80:
                    raise ValueError("Expected an 80-column observation in mpc7.txt")
                tag = f"{len(originals):05X}"
                if len(tag) > 5:
                    raise ValueError("Too many observations for desktop Find_Orb")
                originals[tag] = observation
                designation_counts[observation[:12]] += 1
                # dos_find echoes the five reference columns with each residual,
                # even when it sorts observations or rewrites their coordinates.
                input_file.write(
                    observation[:MPC_REFERENCE.start]
                    + tag
                    + observation[MPC_REFERENCE.stop:]
                    + "\n"
                )

        completed_process = subprocess.run(
            ["dos_find", str(input_path), "-k", PARAM.COIAS_DATA_PATH],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=60,
            text=True,
        )

    with open("log.txt", "a") as log_file:
        log_file.write(completed_process.stdout)
        log_file.write(completed_process.stderr)
    if completed_process.returncode != 0:
        return completed_process.returncode

    result_by_designation = {}
    for line in completed_process.stdout.splitlines():
        if not line.strip():
            continue
        # dos_find adds a leading space before the 80-column record.
        record, residuals = line[1:81], line[81:]
        if not residuals.startswith(" |") or len(residuals[2:].split()) != 2:
            raise ValueError("Invalid residual row from desktop Find_Orb")
        if not all(math.isfinite(float(value)) for value in residuals[2:].split()):
            raise ValueError("Non-finite residual from desktop Find_Orb")
        if record[64] == "x":
            raise ValueError("Desktop Find_Orb excluded an observation")
        observation = originals.pop(record[MPC_REFERENCE], None)
        if observation is None:
            raise ValueError("Unknown or repeated observation reference from desktop Find_Orb")
        # Downstream filters expect observations of each original designation
        # to be consecutive, even if dos_find groups multiple aliases together.
        result_by_designation.setdefault(observation[:12], []).append(
            observation + residuals + "\n"
        )

    # dos_find deliberately skips objects with fewer than two observations.
    # Keep singletons in the input in case dos_find combines them with an alias;
    # only tolerate their absence after validating the returned residuals.
    missing_designations = {observation[:12] for observation in originals.values()}
    if any(designation_counts[name] != 1 for name in missing_designations):
        raise ValueError("Desktop Find_Orb did not return a residual for every observation")
    if missing_designations:
        with open("log.txt", "a") as log_file:
            for name in sorted(missing_designations):
                log_file.write(f"Desktop Find_Orb returned no residual for single observation: {name.strip()}\n")

    with open("result.txt", "w", newline="\n") as result_file:
        for result_lines in result_by_designation.values():
            result_file.writelines(result_lines)
    return 0


### FUNCTIONS #######################################################
def request_find_orb(mpcformat, orbit_type=-2):
    """
    Parameters
    ----------
    mpcformat : list
    list of mpcformat
    orbit_type : int
    integer of orbit type defined in Find_Orb
    (-2:AUTO, -1:Barycentric,3:Geocentric)
    """
    pluto_url = "https://www.projectpluto.com/cgi-bin/fo/fo_serve.cgi"
    params = dict(
        TextArea="\n".join(mpcformat),
        stepsize="1",
        faint_limit="99",
        ephem_type="0",
        sigmas="on",
        motion="0",
        element_center=orbit_type,
        epoch="default",
        resids="0",
        language="e",
    )
    r = requests.post(pluto_url, data=params, timeout=(10, 30))
    r.raise_for_status()

    return r.text


def get_imformation_from_findorb_html(htmlDocument, ndata):
    soup = BeautifulSoup(htmlDocument, features="lxml")

    # ---extract a, e, i-------------------------------
    orbElemStrList = soup.find(
        "a", href="https://www.projectpluto.com/mpec_xpl.htm#elems"
    ).next_sibling.split("\n")

    ## hyperbolic orbit or insane observations
    ## 双曲線軌道は貴重なので, 誤差0として返す
    if orbElemStrList[3][0] == "q":
        residuals = [["0.00", "0.00"] for i in range(ndata)]
        retDict = {
            "orbElemSentence": "We do not calculate orbital elements for a possible hyperbolic object.\n",
            "sizeSentence": "We do not calculate its size for a possible hyperbolic object.\n",
            "obsArcSentence": "We do not calculate observatinal arc for a possible hyperbolic object.\n",
            "residuals": residuals,
        }
        return retDict

    ## large error
    if orbElemStrList[5].split()[2] != "+/-":
        a = orbElemStrList[5].split()[1]
        da = "largeError"
        e = orbElemStrList[6].split()[1]
        de = "largeError"
        i = orbElemStrList[6].split()[3]
        di = "largeError"
    ## small error
    else:
        a = orbElemStrList[5].split()[1]
        da = orbElemStrList[5].split()[3]
        e = orbElemStrList[6].split()[1]
        de = orbElemStrList[6].split()[3]
        i = orbElemStrList[6].split()[5]
        di = orbElemStrList[6].split()[7]
    # -------------------------------------------------

    # ---extract MOIDs: Ea-----------------------------
    MOIDsEa = "NoData"
    comments = soup.find_all(string=lambda text: isinstance(text, Comment))
    for c in comments:
        if c.split()[0] == "MOIDs:" and c.split()[1] == "Me":
            MOIDsEa = c.split()[6]
    # -------------------------------------------------

    # ---extract size sentence-------------------------
    sizeSentence = (
        soup.find("a", href="https://www.minorplanetcenter.net/iau/lists/Sizes.html")[
            "title"
        ]
        + "\n"
    )
    # -------------------------------------------------

    # ---extract observation arc-----------------------
    ## large error
    if orbElemStrList[5].split()[2] != "+/-":
        obsArcSentence = (
            soup.find(
                "a", href="https://www.minorplanetcenter.net/iau/lists/Sizes.html"
            ).next_sibling.split("\n")[1]
            + "\n"
        )
    ## small error
    else:
        obsArcSentence = (
            soup.find(
                "a", href="https://www.minorplanetcenter.net/iau/lists/Sizes.html"
            ).next_sibling.split("\n")[2]
            + "\n"
        )
    # -------------------------------------------------

    # ---extract residuals-----------------------------
    residuals = []
    for n in range(ndata):
        hrefStr = "#o" + str(n + 1).rjust(3, "0")
        residOrgs = (
            soup.find("a", href=hrefStr)
            .next_sibling.next_sibling.next_sibling.replace("(", "")
            .replace(")", "")
            .replace("'", "")
            .split()
        )
        residX = residOrgs[0][len(residOrgs[0]) - 1] + "{0:.2f}".format(
            float(residOrgs[0][0 : len(residOrgs[0]) - 1])
        )
        residY = residOrgs[1][len(residOrgs[1]) - 1] + "{0:.2f}".format(
            float(residOrgs[1][0 : len(residOrgs[1]) - 1])
        )
        residuals.append([residX, residY])
    # -------------------------------------------------

    orbElemSentence = (
        "a="
        + a
        + "+/-"
        + da
        + " e="
        + e
        + "+/-"
        + de
        + " i="
        + i
        + "+/-"
        + di
        + " MOIDs:Ea="
        + MOIDsEa
        + "\n"
    )
    retDict = {
        "orbElemSentence": orbElemSentence,
        "sizeSentence": sizeSentence,
        "obsArcSentence": obsArcSentence,
        "residuals": residuals,
    }
    return retDict


#######################################################################


### MAIN PART #########################################################
try:
    f = open("mpc7.txt", "r")
    lines = f.readlines()
    f.close()

    fResult = open("result.txt", "w", newline="\n")
    fOrbElem = open("orbital_elements_summary_web.txt", "w", newline="\n")

    if os.stat("mpc7.txt").st_size != 0:
        prevObsName = lines[0].split()[0]
        obsList = []
        for l in range(len(lines)):
            print_progress.print_progress(
                nCheckPointsForLoop=9, nForLoop=len(lines), currentForLoop=l
            )

            # --- 天体名が切り替わった直後の行でこのif文の中に入る --------------------------------------------------
            if (
                lines[l].split()[0] != prevObsName
                or len(lines[l].split()) == 0
                or l == len(lines) - 1
            ):
                if l == len(lines) - 1:
                    obsList.append(lines[l].rstrip("\n"))

                # --- online findOrbから情報を得る ------------------------------------------
                try:
                    findOrbResult = get_imformation_from_findorb_html(
                        request_find_orb(obsList), len(obsList)
                    )
                except Exception as exc:
                    raise FindOrbError from exc
                # --- online findOrb終了 -------------------------------------------------

                # --- findOrbで得られた情報書き出し -----------------------------------------
                if len(prevObsName) == 5:
                    fOrbElem.write(
                        prevObsName.ljust(12) + ": " + findOrbResult["orbElemSentence"]
                    )
                    fOrbElem.write("              " + findOrbResult["sizeSentence"])
                    fOrbElem.write("              " + findOrbResult["obsArcSentence"])

                elif len(prevObsName) == 7:
                    fOrbElem.write(
                        prevObsName.ljust(7) + ": " + findOrbResult["orbElemSentence"]
                    )
                    fOrbElem.write("         " + findOrbResult["sizeSentence"])
                    fOrbElem.write("         " + findOrbResult["obsArcSentence"])

                for o in range(len(obsList)):
                    fResult.write(
                        obsList[o]
                        + " |"
                        + findOrbResult["residuals"][o][0].rjust(10)
                        + findOrbResult["residuals"][o][1].rjust(10)
                        + "\n"
                    )
                # --- findOrb情報書き出し終了 ----------------------------------------------

                obsList = [lines[l].rstrip("\n")]
            # --- 天体名切り替わりif文終了 -------------------------------------------------------------------
            else:
                obsList.append(lines[l].rstrip("\n"))

            prevObsName = lines[l].split()[0]

        fResult.close()
        fOrbElem.close()

except FindOrbError:
    print(
        "You do not connect to the internet or failed to fetch result in findorb.py. We try desktop findorb.",
        flush=True,
    )
    fResult.close()
    fOrbElem.close()
    try:
        # Discard any partial web results before attempting the fallback.
        Path("result.txt").write_text("", encoding="ascii")
        Path("orbital_elements_summary_web.txt").write_text("", encoding="ascii")
        error = int(run_desktop_find_orb(lines) != 0)
        errorReason = 75
    except subprocess.TimeoutExpired:
        print("dos_find command timed out after 60 seconds.", flush=True)
        error = 1
        errorReason = 76
    except (OSError, ValueError):
        print(traceback.format_exc(), flush=True)
        error = 1
        errorReason = 75

except FileNotFoundError:
    print("Some previous files are not found in findorb.py!", flush=True)
    print(traceback.format_exc(), flush=True)
    error = 1
    errorReason = 74

except Exception:
    print("Some errors occur in findorb.py!", flush=True)
    print(traceback.format_exc(), flush=True)
    error = 1
    errorReason = 75

else:
    error = 0
    errorReason = 74

finally:
    errorFile = open("error.txt", "a")
    errorFile.write("{0:d} {1:d} 704 \n".format(error, errorReason))
    errorFile.close()

    if error == 1:
        print_detailed_log.print_detailed_log(dict(globals()))
#######################################################################
