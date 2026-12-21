#!/usr/bin/env python3
# -*- coding: UTF-8 -*
# Regular expressions for COIAS

import re

PROVID_DESIG_FIRST_LETTER = re.compile(r"^     [IJK_]")
PERMANENT_DESIG_FIRST_LETTER = re.compile(r"^[\w~]")

HNAME = re.compile(r"^H\d{6}")
PROVID_DESIG = re.compile(r"^([IJK_]......|[PCAXDI][IJK_]......)")
PERMANENT_DESIG = re.compile(r"^(\w\d{4}|~....)")
HNAME_ANYWHERE = re.compile(r"H\d{6}")
PROVID_DESIG_ANYWHERE = re.compile(r"([IJK_]......|[PCAXDI][IJK_]......)")
PERMANENT_DESIG_ANYWHERE = re.compile(r"(\w\d{4}|~....)")
