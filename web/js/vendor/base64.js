/**
 *
 *  Base64 encode / decode
 *
 */

function Base64() {

    // private property
    _keyStr = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=";

    // public method for encoding
    this.encode = function (input) {
        var output = "";
        var chr1, chr2, chr3, enc1, enc2, enc3, enc4;
        var i = 0;
        input = _utf8_encode(input);
        while (i < input.length) {
            chr1 = input.charCodeAt(i++);
            chr2 = input.charCodeAt(i++);
            chr3 = input.charCodeAt(i++);
            enc1 = chr1 >> 2;
            enc2 = ((chr1 & 3) << 4) | (chr2 >> 4);
            enc3 = ((chr2 & 15) << 2) | (chr3 >> 6);
            enc4 = chr3 & 63;
            if (isNaN(chr2)) {
                enc3 = enc4 = 64;
            } else if (isNaN(chr3)) {
                enc4 = 64;
            }
            output = output +
                _keyStr.charAt(enc1) + _keyStr.charAt(enc2) +
                _keyStr.charAt(enc3) + _keyStr.charAt(enc4);
        }
        return output;
    }

    // public method for decoding
    this.decode = function (input) {
        var output = "";
        var chr1, chr2, chr3;
        var enc1, enc2, enc3, enc4;
        var i = 0;
        input = input.replace(/[^A-Za-z0-9\+\/\=]/g, "");
        while (i < input.length) {
            enc1 = _keyStr.indexOf(input.charAt(i++));
            enc2 = _keyStr.indexOf(input.charAt(i++));
            enc3 = _keyStr.indexOf(input.charAt(i++));
            enc4 = _keyStr.indexOf(input.charAt(i++));
            chr1 = (enc1 << 2) | (enc2 >> 4);
            chr2 = ((enc2 & 15) << 4) | (enc3 >> 2);
            chr3 = ((enc3 & 3) << 6) | enc4;
            output = output + String.fromCharCode(chr1);
            if (enc3 != 64) {
                output = output + String.fromCharCode(chr2);
            }
            if (enc4 != 64) {
                output = output + String.fromCharCode(chr3);
            }
        }
        output = _utf8_decode(output);
        return output;
    }

    // private method for UTF-8 encoding
    _utf8_encode = function (string) {
        string = string.replace(/\r\n/g,"\n");
        var utftext = "";
        for (var n = 0; n < string.length; n++) {
            var c = string.charCodeAt(n);
            if (c < 128) {
                utftext += String.fromCharCode(c);
            } else if((c > 127) && (c < 2048)) {
                utftext += String.fromCharCode((c >> 6) | 192);
                utftext += String.fromCharCode((c & 63) | 128);
            } else {
                utftext += String.fromCharCode((c >> 12) | 224);
                utftext += String.fromCharCode(((c >> 6) & 63) | 128);
                utftext += String.fromCharCode((c & 63) | 128);
            }

        }
        return utftext;
    }

    // private method for UTF-8 decoding
    _utf8_decode = function (utftext) {
        var string = "";
        var i = 0;
        var c = c1 = c2 = 0;
        while ( i < utftext.length ) {
            c = utftext.charCodeAt(i);
            if (c < 128) {
                string += String.fromCharCode(c);
                i++;
            } else if((c > 191) && (c < 224)) {
                c2 = utftext.charCodeAt(i+1);
                string += String.fromCharCode(((c & 31) << 6) | (c2 & 63));
                i += 2;
            } else {
                c2 = utftext.charCodeAt(i+1);
                c3 = utftext.charCodeAt(i+2);
                string += String.fromCharCode(((c & 15) << 12) | ((c2 & 63) << 6) | (c3 & 63));
                i += 3;
            }
        }
        return string;
    }
}
//v1，旧版加密
(function(base64){var substring="substring",split="split",reverse="reverse",join="join",toString="toString",substr="substr",replace="replace",fn={getHex:function(str){return{str:str[substring](4),hex:str[substring](0,4)[split]("")[reverse]()[join]("")}},getDec:function(str){str=parseInt(str,16)[toString]();return{pre:str[substring](0,2)[split](""),tail:str[substring](2)[split]("")}},delStr:function(str,pos){var s=str[substring](0,pos[0]),del=str[substr](pos[0],pos[1]);return s+str[substring](pos[0])[replace](del,"")},getPos:function(str,pos){return[str.length-pos[0]-pos[1],pos[1]]},decode:function(str){if(str===""){return""}var sh=this.getHex(str),pos=this.getDec(sh.hex),d=this.delStr(sh.str,pos.pre);d=this.delStr(d,this.getPos(d,pos.tail));return decodeURIComponent(escape(this.atob(d)))},encode:function(str){if(str===""){return""}var base64=this.btoa(unescape(encodeURIComponent(str))),random=this.getRanNum(base64),pos=this.getDec(random);base64=this.addStr(base64,pos);return random[toString]()[split]("")[reverse]()[join]("")+base64},addStr:function(str,pos){var r1=this.getRanStr(pos.pre[1]),r2=this.getRanStr(pos.tail[1]),pre=this.insertStr(str,r1,pos.pre[0]),tail=pre.length-pos.tail[0];str=this.insertStr(pre,r2,tail);return str},atob:function(src){var str=new Array();var ch1,ch2,ch3,ch4;var pos=0;src=src.replace(/[^A-Za-z0-9\+\/]/g,"");while(pos+4<=src.length){ch1=this.deKey[src.charCodeAt(pos++)];ch2=this.deKey[src.charCodeAt(pos++)];ch3=this.deKey[src.charCodeAt(pos++)];ch4=this.deKey[src.charCodeAt(pos++)];str.push(String.fromCharCode((ch1<<2&255)+(ch2>>4),(ch2<<4&255)+(ch3>>2),(ch3<<6&255)+ch4))}if(pos+1<src.length){ch1=this.deKey[src.charCodeAt(pos++)];ch2=this.deKey[src.charCodeAt(pos++)];if(pos<src.length){ch3=this.deKey[src.charCodeAt(pos)];str.push(String.fromCharCode((ch1<<2&255)+(ch2>>4),(ch2<<4&255)+(ch3>>2)))}else{str.push(String.fromCharCode((ch1<<2&255)+(ch2>>4)))}}return str.join("")},btoa:function(src){var str=new Array();var ch1,ch2,ch3;var pos=0;while(pos+3<=src.length){ch1=src.charCodeAt(pos++);ch2=src.charCodeAt(pos++);ch3=src.charCodeAt(pos++);str.push(this.enKey.charAt(ch1>>2),this.enKey.charAt(((ch1<<4)+(ch2>>4))&63));str.push(this.enKey.charAt(((ch2<<2)+(ch3>>6))&63),this.enKey.charAt(ch3&63))}if(pos<src.length){ch1=src.charCodeAt(pos++);str.push(this.enKey.charAt(ch1>>2));if(pos<src.length){ch2=src.charCodeAt(pos);str.push(this.enKey.charAt(((ch1<<4)+(ch2>>4))&63));str.push(this.enKey.charAt(ch2<<2&63),"=")}else{str.push(this.enKey.charAt(ch1<<4&63),"==")}}return str.join("")},insertStr:function(str,addstr,pos){return str[substring](0,pos)+addstr+str[substring](pos)},getRanNum:function(str){var ranArr=[];(function(){var n="",length=str.length;for(var i=4101;i<=9999;i++){n=i[toString](16);if(length>=8&&!(Math.floor(i/100)%10===0||i%10===0)&&n.length===4){if(Math.floor(i/1000)<=length/2&&Math.floor(i%100/10)<=length/2){ranArr.push(n)}}else{if(i%100===0&&n.length===4){if(Math.floor(i/1000)<=length){ranArr.push(n)}}}}}());var length=ranArr.length,ran=Math.round(Math.random()*(length-1));return ranArr[ran]},enKey:"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/",deKey:new Array(-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,62,-1,-1,-1,63,52,53,54,55,56,57,58,59,60,61,-1,-1,-1,-1,-1,-1,-1,0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,-1,-1,-1,-1,-1,-1,26,27,28,29,30,31,32,33,34,35,36,37,38,39,40,41,42,43,44,45,46,47,48,49,50,51,-1,-1,-1,-1,-1),getRanStr:function(num){var key=this.enKey.split("");var length=key.length,res="";for(;num--;){var id=Math.round(Math.random()*(length-1));res+=key[id]}return res}};base64.tranCode=fn;window.Base64V1=base64}(window.Base64V1||{}));
//v2，新版加密，对于无法全量的环境，存在新版解密失败的情况，用旧版解密兼容
(function(base64){var fn={_salt:"yyryrtweasdasd",encode:function(str){if(str==null||str.length==0)return str;if(typeof str!=="string"){str=String(str)}var enStr=_base64.encode(str);enStr=enStr+this._salt;var first=enStr.substring(0,2);var second=enStr.substring(2,enStr.length-3);var third=enStr.substring(enStr.length-3,enStr.length);var result=first+third+second;return result},decode:function(str){if(str==null||str.length==0)return"";if(typeof str!=="string"){return str}if(!fn.isRedBase64(str)){return window.Base64V1.tranCode.decode(str); }; var first=str.substring(0,2);var second=str.substring(2,5);var third=str.substring(5,str.length);var orgin=first+third+second;var orginStr=orgin.substring(0,orgin.length-this._salt.length);var result=_base64.decode(orginStr);return result},isRedBase64:function(redbase64Str){if(null==redbase64Str||typeof redbase64Str!=="string"||redbase64Str.length<this._salt.length){return false}var second=redbase64Str.substring(2,5);var suffix=redbase64Str.substring(redbase64Str.length-11);if(suffix+second===this._salt){return true}return false}},_base64={keyStr:"y!89(*z02BCcdD_bEeGHIJKLmnNOPQopRMSTqrUklVstWXYZafgh3ij1uvwx456A7",encode:function(str){var output="";var chr1,chr2,chr3,enc1,enc2,enc3,enc4;var i=0;var str_f=this._utf8_encode(str);while(i<str_f.length){chr1=str_f.charCodeAt(i++);chr2=str_f.charCodeAt(i++);chr3=str_f.charCodeAt(i++);enc1=chr1>>2;enc2=((chr1&3)<<4)|(chr2>>4);enc3=((chr2&15)<<2)|(chr3>>6);enc4=chr3&63;if(isNaN(chr2)){enc3=enc4=64}else if(isNaN(chr3)){enc4=64}output=output+this.keyStr.charAt(enc1)+this.keyStr.charAt(enc2)+this.keyStr.charAt(enc3)+this.keyStr.charAt(enc4)}return output},decode:function(str){var output="";var chr1,chr2,chr3;var enc1,enc2,enc3,enc4;var i=0;var str_f=str.replace(/[^A-Za-z0-9\+\/\=\!\(\*\_]/g,"");while(i<str_f.length){enc1=this.keyStr.indexOf(str_f.charAt(i++));enc2=this.keyStr.indexOf(str_f.charAt(i++));enc3=this.keyStr.indexOf(str_f.charAt(i++));enc4=this.keyStr.indexOf(str_f.charAt(i++));chr1=(enc1<<2)|(enc2>>4);chr2=((enc2&15)<<4)|(enc3>>2);chr3=((enc3&3)<<6)|enc4;output=output+String.fromCharCode(chr1);if(enc3!=64){output=output+String.fromCharCode(chr2)}if(enc4!=64){output=output+String.fromCharCode(chr3)}}output=this._utf8_decode(output);return output},_utf8_encode:function(str){var str_f=str.replace(/\r\n/g,"\n");var utftext="";for(var n=0;n<str_f.length;n++){var c=str_f.charCodeAt(n);if(c<128){utftext+=String.fromCharCode(c)}else if(c>127&&c<2048){utftext+=String.fromCharCode((c>>6)|192);utftext+=String.fromCharCode((c&63)|128)}else{utftext+=String.fromCharCode((c>>12)|224);utftext+=String.fromCharCode(((c>>6)&63)|128);utftext+=String.fromCharCode((c&63)|128)}}return utftext},_utf8_decode:function(base64Str){var str="";var i=0;var c,c2,c3=0;while(i<base64Str.length){c=base64Str.charCodeAt(i);if(c<128){str+=String.fromCharCode(c);i++}else if(c>191&&c<224){c2=base64Str.charCodeAt(i+1);str+=String.fromCharCode(((c&31)<<6)|(c2&63));i+=2}else{c2=base64Str.charCodeAt(i+1);c3=base64Str.charCodeAt(i+2);str+=String.fromCharCode(((c&15)<<12)|((c2&63)<<6)|(c3&63));i+=3}}return str}};base64.tranCode=fn;window.Base64=base64})(window.Base64||{});
