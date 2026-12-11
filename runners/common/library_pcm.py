# SPDX-License-Identifier: MIT
"""Strict negotiated evidence for frozen library proprietary PCM profiles."""
import re

PROFILES = {"x2-31200":"x2", "k56-real":"k56", "k56-v2":"k56", "k56-60k":"k56"}


def validate(mode, law, policy):
    if mode not in PROFILES or law not in ("ulaw","alaw") or policy != "auto":
        raise ValueError("Unsupported proprietary PCM profile")
    if mode == "k56-60k" and law != "ulaw":
        raise ValueError("Private K56flex 60k tables require mu-law")


def observe(mode, log, *, originator, law):
    base = PROFILES[mode]
    marker = re.findall(r"^MODEMLAB_G711_LAW (ulaw|alaw)$",log,re.M)
    rates = re.findall(r"^MODEMLAB_PCM_PROFILE (\S+) tx=(\d+) rx=(\d+)$",log,re.M)
    tx,rx = (int(rates[0][1]),int(rates[0][2])) if len(rates)==1 else (0,0)
    up,down = (tx,rx) if originator else (rx,tx)
    token = "x2" if base=="x2" else r"k56(?:flex)?"
    banners = re.findall(r"^CONNECT \d+/\d+ ("+token+r")$",log,re.M|re.I)
    good = bool(marker==[law] and len(rates)==1 and rates[0][0]==mode
                and len(banners)==1 and up>0 and down>0)
    if base=="x2":
        x = re.findall(r"^MODEMLAB_X2_FINAL law=(\d+) marker=(-?\d+) asked=(\d+) up=(\d+)$",log,re.M)
        record = re.findall(r"^MODEMLAB_X2_RECORD ([0-9a-f]+) ([0-9a-f]+)$",log,re.M|re.I)
        good = bool(good and up==31200 and len(x)==1 and x[0][0]==str(int(law=="alaw"))
                    and int(x[0][1])>=0 and int(x[0][2])>0 and x[0][3]=="31200"
                    and len(record)==1 and record[0][0].lower()=="f37c")
    else:
        k = re.findall(r"^MODEMLAB_K56_FINAL law=(\d+) agreed=(\d+) chosen=(\d+)$",log,re.M)
        train = re.findall(r"^MODEMLAB_K56_TRAIN offered=(\d+) profile=(\d+) trn1b=(\d+) js=(\d+)$",log,re.M)
        good = bool(good and k==[(str(int(law=="alaw")),"1","2")] and len(train)==1)
        if good and mode=="k56-real":
            good = train[0][1]=="1" and train[0][2]=="1" and int(train[0][3])>0
        if good and mode=="k56-v2" and not originator:
            good = train[0][0]=="2"
        if good and mode=="k56-60k":
            good = law=="ulaw" and down==60000
    return {"verified":bool(good),"mode":mode,"law":law,"tx":tx,"rx":rx}


def bilateral(caller,answerer):
    return bool(caller.get("verified") is True and answerer.get("verified") is True
        and caller.get("mode")==answerer.get("mode")
        and caller.get("law")==answerer.get("law")
        and caller.get("tx")==answerer.get("rx") and caller.get("rx")==answerer.get("tx"))
