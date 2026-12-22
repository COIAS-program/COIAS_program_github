#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: 2022/08/05 22:00 sugiura
# Timestamp: 2023/06/01 22:00 urakawa
# Timestamp: 2025/11/13 21:00 Gemini & urakawa modified
# Timestamp: 2026/01/10 04:10 Gemini & urakawa modified
# Timestamp: 2026/02/01 22:53 Gemini & urakawa modified
###################################################################################################
# memo_manual.txtに記載された手動測定で得られた手動測定天体の長方形アパーチャーの情報を元にして,
# それらのアパーチャー測光を行い, 手動測定天体の等級とその誤差を計算する.
#
# (Gemini 2025/11/13 修正)
# 測光と誤差計算は、ビニングなし画像(warp-HSC-*.fits)を用いて行う。
# 測光: ビニングなしHDU[1] (科学データ)
# 誤差: ビニングなしHDU[3] (分散データ)
#
# ゼロ点(Z_P)、WCS、ビニング数(NBIN)は、従来通り
# ビニングあり画像(warp*_bin_nonmask.fits)のヘッダから取得する。
#
# 入力: memo_manual.txt
# 　　  書式: 新天体番号(Hなし) 画像番号 手動天体座標[X Y](pixel) アパーチャーを定義する3点[X Y](pixel)x3組
# 　　  "warp*_bin_nonmask.fits" (ビニングあり)
# 　　    ヘッダ情報(WCS, Z_P, NBIN)の取得に使用
# 　　  "warp-HSC-*.fits" (ビニングなし)
# 　    測光(HDU[1])と誤差計算(HDU[3])に使用
# 出力: listb3.txt
# 　　    測光の結果および座標をra, decに変換した結果が記入されたファイル
# 　　    書式: 新天体番号(Hなし) jd ra[degree] dec[degree] mag magerr Xpixel Ypixel フィルター 画像番号
####################################################################################################
# 測光方法の見直しを実施。
# 1. 測光誤差は誤差情報の入ったvariance(分散)データで推定する。varianceデータは、ビニングなしwarp画像のHDU[3]に格納されてる。
# 2. 測光及び測光誤差の推定はビニングなしデータに対して行う方式に変更
# 2の補足. 誤差推定だけ推定のためにビニングありデータのHDU[2]にvarianceデータを計算して格納しようとしたが、ビニングあり画像を全て更新する必要があった。
# またHDD容量が不足する懸念があったので、この方式は取らずに全ての測光をビニングなしデータに対して行うこととした。
####################################################################################################
# (2026/01/10 修正)
# 179-183のintをfloatに
# (2026/02/01 修正)
# VarianceにNanが含まれている時の回避処理を追加。115行目
####################################################################################################
from astropy.io import fits
from astropy.wcs import wcs
from photutils import RectangularAperture
# from photutils import RectangularAnnulus # (不要)
from photutils import aperture_photometry
import math
import glob
import traceback
import os
import sys
import calcrect
import numpy as np
import print_detailed_log
import visitsort
import PARAM
from warp_provenance import WarpPairingError, verify_warp_pairing
# from scipy.stats import sigmaclip # (不要)

### FUNCTION: PHOTOMETRY AND RADEC ###################
def get_photometry_and_radec(
    scidata_binned_header,
    image_data_unbinned,
    variance_data_unbinned,
    threeAparturePoints,
    nbin,
    zm,
):
    # ---calc rect and radec---
    # アパーチャの形状パラメータはビニング画像のピクセル座標系で計算
    rect = calcrect.calc_rectangle_parameters(
        threeAparturePoints[0], threeAparturePoints[1], threeAparturePoints[2]
    )
    if rect == None:
        return None

    # WCSはビニング画像のヘッダから取得
    w1 = wcs.WCS(scidata_binned_header)
    # RA, Decはビニング画像の中心ピクセル座標から計算
    radec = w1.wcs_pix2world([rect["center"]], 0)

    # ---photometry------------
    # (不要: スカイアニュラスの計算)
    # (不要: ローカルスカイの計算ロジック 51-119行目)

    # --- 1. ビニングなし画像用の測光アパーチャを作成 ---
    # nbin は 2x2, 4x4 などの「片側のビニング数」 (例: 2 or 4)
    binning_factor_linear = nbin

    # ビニングなし画像上の座標とサイズに変換
    position_unbinned = (
        rect["center"][0] * binning_factor_linear,
        rect["center"][1] * binning_factor_linear,
    )
    w_unbinned = rect["width"] * binning_factor_linear
    h_unbinned = rect["height"] * binning_factor_linear
    # 角度(theta)はビニングの有無で変わらない
    theta_unbinned = rect["angle"]

    # ビニングなし画像上で測光するためのアパーチャ
    ap_unbinned = RectangularAperture(
        position_unbinned, w=w_unbinned, h=h_unbinned, theta=theta_unbinned
    )

    # --- 2. ビニングなし画像でフラックスと誤差を測定 ---

    # ビニングなし科学データ(HDU[1])でフラックスを測定
    phot_table_flux_unbinned = aperture_photometry(
        image_data_unbinned, ap_unbinned, method="subpixel", subpixels=5
    )
    final_sum = phot_table_flux_unbinned["aperture_sum"][0]

    # ビニングなし分散データ(HDU[3])で分散の合計を測定
    phot_table_var_unbinned = aperture_photometry(
        variance_data_unbinned, ap_unbinned, method="subpixel", subpixels=5
    )
    variance_sum_unbinned = phot_table_var_unbinned["aperture_sum"][0]
    
    # ★★★ 追加: VarianceにNaNが含まれる場合の回避処理 ★★★
    if np.isnan(variance_sum_unbinned):
        return None
    # ★★★ 追加ここまで ★★★

    # 誤差(標準偏差)は、分散の合計の平方根
    final_sum_err = np.sqrt(np.maximum(variance_sum_unbinned, 0))

    # (不要: 従来のスカイ引き算と nbin*nbin 補正)
    # bkg_mean = bkgflux_table["aperture_sum"][0] / sap.area
    # bkg_sum = bkg_mean * ap.area
    # final_sum = nbin * nbin * (rawflux_table["aperture_sum"][0] - bkg_sum)

    if np.isnan(final_sum) or final_sum <= 0:
        return None

    # 等級を計算 (ゼロ点 ZM はビニングありヘッダから、final_sum はビニングなし測光から)
    mag = round(zm - 2.5 * math.log10(final_sum), 3)

    # (不要: 従来のSNRベースの誤差計算)
    # sigma_ron = ...
    # gain = ...
    # S_star = ...
    # Noise = ...
    # SNR = ...

    # 等級誤差を計算 (m_err ≈ 1.0857 * (flux_err / flux))
    mage = round(1.0857 * (final_sum_err / final_sum), 3)

    return {"ra": radec[0, 0], "dec": radec[0, 1], "mag": mag, "mage": mage}


######################################################

try:
    ### suppress warnings ################################
    if not sys.warnoptions:
        import warnings

        warnings.simplefilter("ignore")

    if not os.path.isfile("memo_manual.txt"):
        empty = []
        np.savetxt("listb3.txt", empty, fmt="%s")
    else:
        # ---open and store input data-------------------------
        fInput = open("memo_manual.txt", "r")
        linesInput = fInput.readlines()
        fInput.close()
        # -----------------------------------------------------

        # ---read scidata (binned and unbinned)----------------
        scidataNames_binned = sorted(glob.glob("warp*_bin_nonmask.fits"))
        scidataNames_unbinned = sorted(
            glob.glob("warp-HSC-*.fits"), key=visitsort.key_func_for_visit_sort
        )

        if not PARAM.IS_WEB_COIAS:
            verify_warp_pairing(scidataNames_binned, scidataNames_unbinned)
        elif len(scidataNames_binned) != len(scidataNames_unbinned):
            raise ValueError(
                "binned files ({0:d}) and unbinned files ({1:d}) do not match!".format(
                    len(scidataNames_binned), len(scidataNames_unbinned)
                )
            )
        # -----------------------------------------------------

        # ---open output file----------------------------------
        fOutput = open("listb3.txt", "w", newline="\n")
        # -----------------------------------------------------

        # ---main loop-----------------------------------------
        for i in range(len(linesInput)):
            contents = linesInput[i].split()
            name = contents[0]
            NImage = int(contents[1])
            clickedPosition = [float(contents[2]), float(contents[3])]
            threeAparturePoints = [
                [float(contents[4]), float(contents[5])],
                [float(contents[6]), float(contents[7])],
                [float(contents[8]), float(contents[9])],
            ]

            # ---read fits and related information
            # ビニングあり画像を開き、ヘッダ情報(HDU[0])を取得
            with fits.open(scidataNames_binned[NImage]) as scidata_binned:
                scidata_binned_header = scidata_binned[0].header
                fil = scidata_binned_header["FILTER"]
                jd = scidata_binned_header["JD"]
                zm = scidata_binned_header["Z_P"]
                nbin = scidata_binned_header["NBIN"]

            # ビニングなし画像を開き、ピクセルデータ(HDU[1], HDU[3])を取得
            with fits.open(scidataNames_unbinned[NImage]) as scidata_unbinned:
                image_data_unbinned = scidata_unbinned[1].data.astype(np.float64)
                variance_data_unbinned = scidata_unbinned[3].data.astype(np.float64)

            photRaDecDict = get_photometry_and_radec(
                scidata_binned_header,
                image_data_unbinned,
                variance_data_unbinned,
                threeAparturePoints,
                nbin,
                zm,
            )
            if photRaDecDict == None:
                continue

            fOutput.write(
                name
                + " {0:.9f} {1:.7f} {2:.7f} {3:.3f} {4:.3f} {5:.2f} {6:.2f} ".format(
                    jd,
                    photRaDecDict["ra"],
                    photRaDecDict["dec"],
                    photRaDecDict["mag"],
                    photRaDecDict["mage"],
                    clickedPosition[0],
                    clickedPosition[1],
                )
                + fil
                + " "
                + str(NImage)
                + "\n"
            )
            # -----------------------------------------------------

except WarpPairingError as exc:
    print(f"Original image verification failed: {exc}", flush=True)
    error = 1
    errorReason = 85
    raise SystemExit(1)

except FileNotFoundError:
    print(
        "Some previous files are not found in photometry_manual_objects.py!", flush=True
    )
    print(traceback.format_exc(), flush=True)
    error = 1
    errorReason = 84

except Exception:

    print("Some errors occur in photometry_manual_objects.py!", flush=True)
    print(traceback.format_exc(), flush=True)
    error = 1
    errorReason = 85

else:
    error = 0
    errorReason = 84

finally:
    errorFile = open("error.txt", "a")
    errorFile.write("{0:d} {1:d} 802 \n".format(error, errorReason))
    errorFile.close()

    if error == 1:
        print_detailed_log.print_detailed_log(dict(globals()))
