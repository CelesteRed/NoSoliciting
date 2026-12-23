import json
import struct

from nosoliciting.common import FUSE_SENTINEL, sha256_bytes


def make_asar(files: dict[str, bytes], unpacked: tuple[str, ...] = ()) -> bytes:
    header: dict = {"files": {}}
    data = bytearray()
    for path, content in files.items():
        node = header
        parts = path.split("/")
        for part in parts[:-1]:
            node = node["files"].setdefault(part, {"files": {}})
        if path in unpacked:
            node["files"][parts[-1]] = {"size": len(content), "unpacked": True}
            continue
        node["files"][parts[-1]] = {
            "size": len(content), "offset": str(len(data)),
            "integrity": {"algorithm": "SHA256", "hash": sha256_bytes(content), "blockSize": 4194304,
                          "blocks": [sha256_bytes(content)]},
        }
        data += content
    hdr = json.dumps(header).encode()
    string_part = struct.pack("<I", len(hdr)) + hdr
    string_part += b"\0" * (-len(string_part) % 4)
    pickle = struct.pack("<I", len(string_part)) + string_part
    return struct.pack("<II", 4, len(pickle)) + pickle + bytes(data)


def make_exe(header_hash: str, integrity_fuse: bool) -> bytes:
    fuses = b"1011" + (b"1" if integrity_fuse else b"0") + b"1011"
    resource = b'[{"file":"resources\\\\app.asar","alg":"SHA256","value":"' + header_hash.encode() + b'"}]'
    return b"MZ" + b"\0" * 64 + FUSE_SENTINEL + b"\x01\x09" + fuses + b"\0" * 32 + resource + b"\0" * 16


# Minified snippets copied from the real bundles (shortened around the patch sites).
MODRINTH_JS = (
    b"const{width:se}=x;let ae=g(()=>{var e,t;return!!((e=p.value)!=null&&e.user)&&YY(p.value.user)}),"
    b"{width:se,animatedWidth:ce}=sA(ae),ue=w(!navigator.onLine);"
    b"let de=g(()=>b.value&&!ae.value&&p.value!==void 0&&!ue.value),fe=g(()=>p.value!==void 0&&!ae.value);"
    b"async function cA(e=!1){return await Q(`plugin:ads|init_ads_window`,{overrideShown:e,"
    b"dpr:window.devicePixelRatio,size:sA().adSize.value})}"
    b"async function mA(){return await Q(`plugin:ads|should_show_ads_consent_popup`)}"
    b"async function hA(e){return await Q(`plugin:ads|perform_ads_consent_action`,{action:e})}"
)

CURSEFORGE_JS = (
    b'Z:e=>{let t,n,_=(0,a.c)(31),{children:A,windowName:I,allowHideOnExit:O,showSubscribeText:F,'
    b'hideSideWhenSubscribed:D}=e,R=(0,i.CUJ)(g),$=(0,i.CUJ)(y),U=(0,l.jl)(b),V=(0,l.jl)(w),W=B??R,'
    b'q="complete"===U&&!(D&&$),K=!$&&"done"===V;return K}'
    b'W:class{webView=null;start(e,t){this.stop(),this.container=e,a.JQ.log("Starting electron ads sdk",t),'
    b'this.createWebView(e,t)}}'
    b'p=(0,r.useEffectEvent)(async e=>{try{if(await n(d)){if(e.aborted)return;h("pending"),await c()}}catch(e){}})'
)

MEDAL_RENDERER_JS = (
    b'var xD=({children:e})=>{const t=Mt("ads-enabled",!0),a=Cl()?.[sr.SKIP_ADS]===!1&&t;'
    b'return(0,s.jsx)(aq,{shouldShowAdUnit:a,children:e})};'
    b'function vy({adContent:e,fallbackContent:t,width:a,height:r,hideWhenModalsOpen:i=!0,'
    b'withActionButtons:l=!0}){const u=Be(_=>_.ads.considerAfk);return e}'
    b'return T?null:(0,s.jsxs)(s.Fragment,{children:[(0,s.jsx)("webview",{ref:C,src:b,'
    b'preload:`file://${MedalEnv.appPath}/ad-webview-preload.js`,style:a})]})'
)
MEDAL_LIBRARY_JS = (
    b"function _t({shouldShowAds:n,sponsorCard:t=null,shouldGroupDays:o=!1,hasRecapCard:r=!1})"
    b"{let a=null;return(t||r)&&n}"
)
