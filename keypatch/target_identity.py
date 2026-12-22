"""Image-specific labels. A filename, display version or product name is not an ID.

Only apply the labels and panel rules to the registered input hash. The input
file itself is still checked by the existing matcher and firmware builder.
Keep this module independent of filesystem paths for bundled Android builds.
"""
from __future__ import annotations

from typing import NamedTuple


class Target(NamedTuple):
    version: str
    mount: str
    board: str
    generation: str
    sha256: str


TARGETS = {
    "ad100": Target("V1.2", "", "", "G3", "3a3d3b917615bb20339f6c355ebe66d8d94e8199509c1e820007542c1ebf4e7c"),
    "ad100proii": Target("V1.07", "", "RF433 V1.07", "G3", "5dd2dd434e0ca531a57fd5ad397a9de1cf4e8acf2374aa6bfc5d7fed17c135dc"),
    "ad1200": Target("V1.2", "", "", "G3", "10568f9f98dbfc638e5bbcd916a31cb24edea0664e80c1e0c6ee4e0df5c44d98"),
    "ad200": Target("V1.60", "", "无 Version A 贴纸", "G3", "fc0f77f1eb1c9f9d6f1f96d15daa5722ae33a57fceffe1da02739530dd798bd0"),
    "ad200_v1": Target("V2.6", "", "初代", "G2", "aafad9dc8fc739c1681ad473366bdd10b36ffa1fac91737218f0cf133a1b4af2"),
    "ad200a": Target("V1.60", "", "有 Version A 贴纸", "G3", "7cf66503f996e45348538b43aacb081bf2448d34e5cb02e8086c5cdfba7b7b2a"),
    "ad200proii_mask": Target("V1.05", "", "", "G3", "30783860ede87b4bd30678cf820a8f2f6e0d8bc505344d42de1d3561c69f400b"),
    "ad300": Target("V1.30", "", "", "G3", "e3be6a63581adb2b3d3225286706ee14d185f8a8ddd18c50ea50069a98765932"),
    "ad300proii": Target("V1.05", "", "", "G3", "04ce6640f12da299bb205165900fa09228f5352e26184bef778b267fa5a718b3"),
    "ad360iic": Target("V2.8", "C", "", "G1", "a40b992962207b1e6d80ede3b38e2e6df62ed6e88b148400f45c4c219893763a"),
    "ad360iin": Target("V2.7", "N", "", "G1", "ae5c07cf2b49d259793d620ca7accfeb8a9703d906826a85347966b1e22e56ad"),
    "ad400": Target("V1.50", "", "", "G3", "7eea75d17dea9d0ab8345ea4410148305ffb755b241132e3c5facd936a429dcb"),
    "ad400proii": Target("V1.21", "", "", "G3", "627081f7e06caa2a66120f9f0628823779b3197beb33c6118ca295f22f129112"),
    "ad600": Target("V2.6", "", "AD600 / B 共包", "G1", "2fc705b51231f3d3305272c7c5c4defefe2eebcf111c4a1afb015dd776571f47"),
    "ad600bm_g3": Target("V1.3", "", "BM 新板 V1.3", "G3", "f7c3927c439a17238a560b593dfff70f91ca80ef919a913de77a6f06e01ab5d7"),
    "ad600bmii": Target("V1.06", "", "", "G3", "3ef3f07671c04d146811e4366a9d52df0587607b08c1febd9ea610e2048233e0"),
    "ad600m": Target("V1.9", "", "M / BM 旧板共包", "G1", "1676a2008487bd7260e7eb728087982a698911c6f2a806c7249d984fd0c2daba"),
    "ad600pro": Target("V1.9", "", "", "G2", "c5ee8043cb2dc86ae2c54558820f21cc44d4b80067bd462a22e72687e72649ac"),
    "ad600proii": Target("V1.13", "", "", "G3", "388518e9d8ef666dde5d36d8a70aa2038ee50ba535705c0390284a6fd3868c0e"),
    "it30proc": Target("V1.02", "C", "", "G3", "2d52743d84fe6f23eb4fefae8a426e56eeee9b1ec02ce28e84df06da26e36bed"),
    "it30prof": Target("V1.02", "F", "", "G3", "ab5ff861068a9e12b114a1c8bfac944b582773305b32876a3970fc883385525a"),
    "it30prol": Target("V1.01", "L", "", "G3", "c2ff69653a063d888b77bea478fd56461832b020e82600b18c6c935224d06820"),
    "it30pron": Target("V1.02", "N", "", "G3", "a6920833d267834e7ff41f537ce8b897bab47234013731ae79b4affcbf41847e"),
    "it30proo": Target("V1.01", "O", "", "G3", "e79a76931020e9ac15b10fe73706ff32571db577d284ad2bc08e2ca25347e8d1"),
    "it30pros": Target("V1.07", "S", "", "G3", "f54deb64665cadb4927bfdf74553402cd33b6f392c3e74a5129bc2377fd16f55"),
    "it32": Target("V1.18", "C/N/S/F/O/L", "普通版", "G3", "34667d1b2b9dabad7b368cd8c711ad56520b327eddf34e76273cef9985705dc2"),
    "it32_wz": Target("V1.18", "C/N/S/F/O/L", "WZ 合作版", "G3", "7b8aad5e5b997dddbe1d8e50d4d76f2351cedbacb483a1ac6f78f8535d8143ea"),
    "it32r": Target("V1.02 Test5", "C/N/S/F/O/L", "Test5 增强底包", "G3", "f5588eb1e835592c3bb5a7fbd596b5dacbb1b2859b55942c1d4aca3a2cdc0213"),
    "luxmaster": Target("V1.02", "", "", "G3", "79e6e1ceb482b26a8aba1b4ccce64890ad7d7ab22fee403455c8103795cd3130"),
    "tt350c": Target("V1.7", "C", "", "G2", "ddc838dd34aecccd45c2717bc89196c03757fedfdfce29c3150b832703bc8d14"),
    "tt350f": Target("V1.2", "F", "", "G2", "aeaf546b52d34f0b0396be267da9327e9e170a2b1885dddf046d79e4b8123f8d"),
    "tt350n": Target("V1.4", "N", "", "G2", "c76f630eb92b39329cf0a3c279ffe1779a541488de968a2385ad8c1286b1ff8f"),
    "tt350o": Target("V1.2", "O", "", "G2", "68a44fbe215b155c5733b57c8a9c3934df9f65abe5664faa70852e8573b0df44"),
    "tt350p": Target("V1.2", "P", "", "G3", "6bbab90f9808fd0cfb18b650c888459af46c94c25b0242eb9c5d871c84965658"),
    "tt350s": Target("V1.8", "S", "", "G2", "961bb38e6231d5ec9d38ea9bc30af29b4432f07b15fd4c9046a4fffe03d44316"),
    "tt685c": Target("V3.4", "C", "", "G1", "6da886c6fe899771b8f71ea44620a633fe2ed2542be7106cd98c5aa9e987c65b"),
    "tt685f": Target("V1.1", "F", "", "G1", "1d996d7ad35ae6ae90211f1c7c46cb763a1812fd0d72594e5a718e692d9c3a2f"),
    "tt685n": Target("V3.3", "N", "", "G1", "b8e6d90d535f1fbc4c0b4e7bc70ffbe867b0bf6fa0d39d240d90e6cdc1345fb6"),
    "tt685o": Target("V1.2", "O", "", "G1", "693cb81108f0c695c2255c25922f5d1f937e9ca39e011f03f02ac2b7c427622a"),
    "tt685s": Target("V2.1", "S", "", "G1", "95e51a6c4ab2a784ba249caceace20ad869b090a590047f84c28e7c890dcda89"),
    "v100c": Target("V1.11", "C", "", "G3", "a3a3107a7198eca7a5b642b299f27e99ccb7f002c29e19f21b48f1b22def75cd"),
    "v100f": Target("V1.03", "F", "", "G3", "fe92fbacce29e2ec22784371900f73bbe3e5052c49cc7e66845c276ab5fc7787"),
    "v100n": Target("V1.05", "N", "", "G3", "f0c033412ac92a062c59f664fb933203c93386da3c80f405988ff4d421ee7b00"),
    "v100o": Target("V1.04", "O", "", "G3", "ed75d761ba9ddc52f9bbc8855480a75298de539f2f48582d0157390e85c3b732"),
    "v100s": Target("V1.06", "S", "", "G3", "f11908d90e71f53fa5cf19329d27b330bffbe12ed5172376b5f82a1b977ecd02"),
    "v1c": Target("V2.0", "C", "", "G3", "4435dda84903cb97cfaf34f7eeb15ecb6168771d60b57da1c346e6a9ca36edfb"),
    "v1f": Target("V1.3", "F", "", "G3", "8b84e5b631df274f7314271cf82419aabd8524e073a031bc1d94c2b32e76fe22"),
    "v1midn": Target("V1.01", "N", "", "G3", "438f775317fb48c194eba8f2d572f62df660b23ecef0ce7bd56a032e0375a074"),
    "v1n": Target("V1.6", "N", "", "G3", "496a4b867e2e455ae228874229e45d6fa7b6478d0cd4ebaa7040f77ba2f0365b"),
    "v1o": Target("V1.3", "O", "", "G3", "9ed1c310f4f398a5bd55e9a0832f3e75fc84bc206eb8ea6f2cb80093c2acd2fe"),
    "v1p": Target("V1.2", "P", "", "G3", "d2a1604af8125606d7cff46a4b6775be6263ef036e02f295ea562e4d957fe3e4"),
    "v1proc": Target("V1.2", "C", "", "G3", "613ab0834694c34cd0802a12e11c9885be0d69df4b96006a5a9487f8e02c110c"),
    "v1prof": Target("V1.1", "F", "", "G3", "7fed345cacb3767304f99e1cce362cabf7c48f4ee8349ebbf2e5592b8bd32aee"),
    "v1pron": Target("V1.2", "N", "", "G3", "00cf8eb8e143bd594aed736428ba3bdc80d0488c5d2f04c08b86c714a9f8b024"),
    "v1proo": Target("V1.1", "O", "", "G3", "dbb35727149594c62957659e3d423aa5689eb3517e3b4a2a4d4e5305f9d90e67"),
    "v1pros": Target("V1.2", "S", "", "G3", "c655d98f744b362841219841fff869f2ff57053be6ff721c7298da0c7f7ce92a"),
    "v1s": Target("V1.8", "S", "", "G3", "87a0600046e1b7c2198a7ac8fac15959bb3a5d582edf44d8e0df38706dcb917a"),
    "v350c": Target("V1.1", "C", "", "G2", "f0b9bb709e501d4f0048bd0f80e2abcd6f0804f164e7102bd11a5a0796ee318c"),
    "v350f": Target("V1.0", "F", "", "G2", "4849573fa9d7386cb2706ad2b606c771e1ce87bdab1268a12b362b53e2ccb97a"),
    "v350n": Target("V1.1", "N", "", "G2", "2a63146d766a401b46b8601dd14248c7dbd48ee16bd3e86de2baa6cac3e18b2f"),
    "v350o": Target("V1.0", "O", "", "G2", "a44e8836e4342a5da915be4fe215c24fb67f23aac42372b62626134af7c7d383"),
    "v350s": Target("V1.0", "S", "", "G2", "a5675da2bc429e725ea012b0ad8ffafbecd4b6fee6859f93e35df64541ca6d0b"),
    "v480c": Target("V1.03", "C", "", "G3", "eb699a6e9b91036d2f28fcf7d45581d9f404d4a2025b274384f5ecb55eb47618"),
    "v480f": Target("V1.03", "F", "", "G3", "84ca232f50a62ceb2d9b24017a3b447a7154bf63f6461ef546a30a6b29077ebf"),
    "v480n": Target("V1.04", "N", "", "G3", "05c99d39df6b06c7f3918e2ce8be678ed4525069e38ccca29375050e8a4c2e37"),
    "v480o": Target("V1.03", "O", "", "G3", "8363b98b347953716bbdaf331ec6873111012082139eee78f443708222ce358d"),
    "v480s": Target("V1.03", "S", "", "G3", "5697f2778c237750ba16f6c5020090ceda26f31c859f133f900abdc52ce727ae"),
    "v860iic": Target("V1.8", "C", "", "G1", "9fcf897f1ccf924438ad17d79d6f636bc07e05c1243e1c69d5c444c9d36c96df"),
    "v860iif": Target("V1.2", "F", "", "G1", "7c3555a002d66e93f90d38a31f794dba2e41719ab5c9801aa1f2e95efe1d0ea4"),
    "v860iiic": Target("V1.3", "C", "", "G3", "8530a7e85ce1098d64d72d7ea4a28f3fdfb489e3d39da49be1ffa166f6ba270d"),
    "v860iiif": Target("V1.1", "F", "", "G3", "7f83b9dac413f8d16b4838aff079ffb10b5056718b5c86482c3097ef227d5308"),
    "v860iiin": Target("V1.1", "N", "", "G3", "8237c55dc83153085c1d7090caf840ec744372807d52245a2362f88522974586"),
    "v860iiio": Target("V1.1", "O", "", "G3", "ee0fc201ef0b22a106ad6ecc86d36abc91743932beaa64a6fa672a9e45afafed"),
    "v860iiis": Target("V1.1", "S", "", "G3", "bdc8f3547808d121f15a6c58b9363c5792c957c2dce2a16b203276ab078d0b20"),
    "v860iin": Target("V1.9", "N", "N 旧板", "G1", "3e96019c8292ad4be09d8532572899f617dc2eed2625f742b34b6d9d4077f643"),
    "v860iin_g3": Target("V2.0", "N", "N 新板 V2.0", "G3", "a77016486670a3c49361c131dae2826c17406404445de2f3e0d009da9ea6ede7"),
    "v860iio": Target("V1.4", "O", "", "G1", "bacbbb78674d3a697032bdca11fa5be3e0c68eaea0bfdedcd98772c86e91f385"),
    "v860iis": Target("V1.7", "S", "", "G1", "4d09e5ec63d3e9789b2bbb26ba250bafd4fffe9018d11dcfd92f4293d14c598c"),
    "x1rc": Target("V26", "C", "新板", "G3", "caceafa3695ecb6ca02743c80350d5d852974fde5c0556ef4985a9f89bc95559"),
    "x1rc_g1": Target("V18", "C", "旧板", "G1", "3ee7b9e7d5468dfe3f3622e86d688012f5d4df963250508172306502829179a6"),
    "x1rn": Target("V22", "N", "新板", "G3", "7acda1a174715e2d04ccd3eacf6c26eac6857e811865bfdf08edc2c929833c82"),
    "x1rn_g1": Target("V22", "N", "旧板", "G1", "d57b9ac277fd1767edbbfa59ac1455c4ec4804eddc9b7bbe5b33915cc1bc86ec"),
    "x1rs": Target("V05", "S", "新板", "G3", "fd9a48f69b6df59f99df97c803e767b6101a57ebb2856394e54d1c677bf913f3"),
    "x1rs_g1": Target("V05", "S", "旧板", "G1", "140da97b37c5c18380bddf50510c6fab235fa191a95cbb7b6b818d83383b76d0"),
    "x1tc": Target("V27", "C", "", "G1", "a7cc725f0348a013b4255d6e89c6732076720f747b468e93a01958361547c21b"),
    "x1tf": Target("V07", "F", "", "G2", "d86a43c563d9601d274018973dc958f720ea63f52bfcdb20fe794b49a8fde8b7"),
    "x1tn": Target("V25", "N", "", "G1", "e158589b9d21e832ba90ee9a6f83bcd17b5a8558f5cc04181295da9d4636aba8"),
    "x1to": Target("V06", "O", "", "G2", "c435539eca682f2ebfcc59cea08c34be07724fad0933604f2a86913167dbc0e1"),
    "x1ts": Target("V19", "S", "", "G1", "133ae9603a415bfd85f312c22636fd513c5b689a5406618921795edfd733d0de"),
    "x2tc": Target("V1.01", "C", "Z02", "G3", "d185e4101ad61422f2ac2bc9ee7ade1e6c245c6002361dfd50ed5f9e7b90210b"),
    "x2tc_v1": Target("V1.4", "C", "早期无标", "G3", "81fe5ad50d9d97c1948c91c9b1037cf0d5fb68b0cd61a2c64eb84c426f2c8378"),
    "x2tc_z01": Target("V1.4", "C", "Z01", "G3", "98b7c58ec4ccefdfd179e1ed18b9a622517ec8c4ca875a3f382ea71145b0d2eb"),
    "x2tf": Target("V1.40", "F", "", "G3", "b9db231c8d11a35ea6c26c3ca51b3c77fa62e5dd4b432edb4d421c6c95f8cecf"),
    "x2tn": Target("V1.43", "N", "无 Z01", "G3", "8c8b4832ca24a5fe4198fa30246c40cab6439d000ad3c6801c97dfb8778e72ed"),
    "x2tn_z01": Target("V1.33", "N", "Z01", "G3", "55b8f3562de277cdf91fa398b0bcb3a5f5b5d59265d2e6041d8891304baa7b7d"),
    "x2to": Target("V1.3", "O", "", "G3", "ef518d14eff1870c3f88d8ea2fa7430a23813ec95537edb7c2dc44e948d32142"),
    "x2tp": Target("V1.3", "P", "", "G3", "02a95365858abe80072639e4113b910b0c4e56bf94cb8a33f085627c2c9c55d1"),
    "x2ts": Target("V1.4", "S", "Z01", "G3", "478476447ff8d55496180facf578662dcbf9a1af0cf21f79df048b7df0a76efc"),
    "x2ts_v1": Target("V1.4", "S", "无 Z01", "G3", "5ef99293fb2182bd2b686e49b767b96384935efbd7a5a0323eae293d85f35c98"),
    "x3c": Target("V1.38", "C", "", "G3", "45fdd9522c432f4be60a470741d3e5c12a7ee629eb2b277aed5187639f85ef62"),
    "x3f": Target("V1.21", "F", "", "G3", "b6ae2e80a1ac053414f27eb77965661f8fdf8781b01922260e19c2dbe28c8889"),
    "x3l": Target("V1.12", "L", "", "G3", "c8b248f5ff5495c8c522908ebcea4d57fef8ac473e2b9989fdf41bde86ddfc2a"),
    "x3n": Target("V1.27", "N", "", "G3", "7bb6f844e2e4bfe2730f8d94c4a23ae56cd21767ad6b16cf2bee36311eb2bc5c"),
    "x3o": Target("V1.09", "O", "", "G3", "bf75182a1525695797ef405c35efa1a492af156d4a87e6a9f87773599e938396"),
    "x3pro": Target("V1.22", "C", "", "G3", "2e2b8a3b5ff70e62c4acddc406b055ea2625e4833a213e81863f96c0da5a911b"),
    "x3prof": Target("V1.08", "F", "", "G3", "182ddff907ed7554492b477da10beb97616ec4d319b4ffe3d0b2de6a5d7cafa8"),
    "x3pron": Target("V1.14", "N", "", "G3", "3ecbd50941f218c28969904ad587616ad99e7d0386b7b2feeb0c138be29ba0e5"),
    "x3proo": Target("V1.08", "O", "", "G3", "875206b6716e1c3f81b4d6306a3433c4efcea9834b78ca97dd48784e2da1606d"),
    "x3pros": Target("V1.11", "S", "", "G3", "4b3465cab7975749dd3d109aa1b6f60ee065402869aa88d7b007325def90e103"),
    "x3s": Target("V1.25", "S", "", "G3", "3cd40ef3f91369d3147c538cf6745f9308d82e14ad94c9bad9c8f129e0753e4d"),
    "xpro2c": Target("V1.52", "C", "", "G3", "b21988ee0325a14b515acbba7171a08ee1fe507a6835800d2ae19a86f48b2f5d"),
    "xpro2f": Target("V1.48", "F", "", "G3", "e06c0bef8478c2831b81a3984015178994a433fba91db3571cd2dc7e38eb9258"),
    "xpro2l": Target("V1.51", "L", "", "G3", "58c3b4c43dc0070e9406f05a8973302d57d3f828839a49537684dc6958f6aa85"),
    "xpro2n": Target("V1.56", "N", "", "G3", "2b2e1174573f0cfa6fae8659aff7707ee833f87cdada0c47032660835908a6bc"),
    "xpro2o": Target("V1.48", "O", "", "G3", "ca420d386c0e52972f2da0e858f5fbefa12b7adb673a0601c27acfe124efde7a"),
    "xpro2s": Target("V1.39", "S", "", "G3", "f82e1943e18a7b5cc99484bd05ba2476da0db399659af4db668bd9c3426d4dc2"),
    "xproc": Target("V2.0", "C", "", "G2", "acdc5215076dde18bd245b13934c58b737f42ece7f2e20cc184329b38a4408ea"),
    "xprof": Target("V1.3", "F", "", "G2", "152c655cd02088fe40d2077cd2fc8972864dc474af943043f080e62efeff5f9f"),
    "xpron": Target("V1.7", "N", "", "G2", "f5e163b2abe5ed33eb8faeb3e2e99d44ff492111bec7f8c2a13ba4b5a324737c"),
    "xproo": Target("V1.3", "O", "", "G2", "33b08ed78dbd937680dbc6477c387c07653361c3148bfbef0984931c759d3d3a"),
    "xprop": Target("V1.2", "P", "", "G3", "771f2fa6ee2ee073caf34f4b192deee2992bb6f3420800f82ee41ebd62dd0922"),
    "xpros": Target("V1.3", "S", "", "G2", "67317bc335b66333e466a87cb4b3a01640a1a938ef58409cba8f67e3884e03f7"),
    "xr": Target("V1.04", "", "", "G3", "53e3ba0abbc9e6229dfb9221236831d0a11685a637744690a8af1239de750a58"),
    "xrs": Target("V1.04", "", "", "G3", "e941eec0106db5a35865d3809c402310eb37de60dd8d42758be85efea8c53422"),
}

# Component indices matter. Two C entries can occur in the same image.
_X5_IT32 = (
    ("X5-0", "N", "e455149bd90a228e091c10e150c781dc9e9e323a9413eb75ede8d5e67ea533a3"),
    ("X5-1", "F", "b095e24f735c8f8b89d2c04ab620d0d6fada5dc070146704664543339beb4a73"),
    ("X5-2", "O", "35ece1d7d87811f2a91370fd91becaade4d557d5459c0f40dc36349ed3d7ec38"),
    ("X5-3", "C", "65fbacc1bc58411dffdfac3f6de6cb5e99c1b42c363e6954e1ae9f830ced9a6c"),
    ("X5-4", "S", "8bb4223397994a387b56a1ed34a32f8b6ea2fb893d285ac1c0928228a93fd858"),
    ("X5-5", "L", "1f2879ade6fb4c91a6e79b957a40888d0b3e19dc8a73dd1d1a78fd88254039e8"),
    ("X5-6", "C", "6ed4695e0abb605517892ffc2379bd6818ec5be368b78732b77486194bed3684"),
)
_X5_IT32R = (
    ("X5-0", "N", "398b690963f09bd4f668ab0fa32afcf1f7d0fdf10501036925a5531896181419"),
    ("X5-1", "F", "31b69e6fc557226f193ac4f605b29ccfcb7ce1e7f4cb5c3c7aef2f182e0694c8"),
    ("X5-2", "O", "39974ef7f121315102a4d0a2f8627a63db1889c32682555518db90eae987847c"),
    ("X5-3", "C", "2b8ca00ec23ba32d5d20ca5fe9852fbb165e271538984b7f44def8140e77244d"),
    ("X5-4", "S", "4fc876dee9ddaf55a8c24b14f2aba348ffc0c908303298682f355586ad9a159f"),
    ("X5-5", "L", "a278c8e3183202b35e3884357e9b950f59e11fcf4cf3c00ade4adbcfdc10cbf0"),
    ("X5-6", "C", "5e286ea80137efeabff88da98455f8199ad03ce4356987e17715dac59792894a"),
)
_COMPONENTS = {
    "it32": _X5_IT32,
    "it32_wz": _X5_IT32,
    "it32r": _X5_IT32R,
}


def identify(info: dict) -> dict:
    did, digest = info["id"], info.get("sha256")
    target = TARGETS.get(did)
    matched = target is not None and target.sha256 == digest
    return {
        "target_id": did, "input_sha256": digest, "matched": matched,
        "input_version": target.version if matched else None,
        "mount": target.mount if matched else None,
        "board": target.board if matched else None,
        "generation": target.generation if matched else None,
        "firmware_version": info.get("firmware_version"),
        "components": [
            {"id": name, "mount": mount, "sha256": sha}
            for name, mount, sha in _COMPONENTS.get(did, ()) if matched
        ],
    }


def resolve_component(identity: dict, digest: str) -> dict | None:
    """Resolve a detached X5 only inside its verified host by full digest.

    The C and Cm labels depend on a different byte than the selected image.
    Never use the displayed name or a previous attachment as a fallback.
    """
    if not identity.get("matched") or not isinstance(digest, str) or len(digest) != 64:
        return None
    did = identity["target_id"]
    if did not in _COMPONENTS or identity["input_sha256"] != TARGETS[did].sha256:
        return None
    matches = [(slot, mount) for slot, mount, sha in _COMPONENTS[did] if sha == digest]
    if len(matches) != 1:
        return None
    slot, mount = matches[0]
    return {"id": slot, "mount": mount, "sha256": digest}
