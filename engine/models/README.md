# Local AI models

## realesr-general-x4v3.onnx

- Model: Real-ESRGAN "realesr-general-x4v3" (SRVGGNetCompact, 4x upscale), by Xintao Wang et al.
- Source weights: https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesr-general-x4v3.pth
  (SHA-256 `8dc7edb9ac80ccdc30c3a5dca6616509367f05fbc184ad95b731f05bece96292`)
- Converted to ONNX (opset 17, float32, dynamic size) with `tools/convert_esrgan.py`.
  SHA-256 of the ONNX file: `4b39a05a8463204094d5336a2b96d61378c5088e6d5f2af922cf3b837e610a4a`
- Licence: BSD 3-Clause (allows commercial use and redistribution; keep this notice).

```
BSD 3-Clause License

Copyright (c) 2021, Xintao Wang
All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this
   list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.

3. Neither the name of the copyright holder nor the names of its
   contributors may be used to endorse or promote products derived from
   this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

ONNX Runtime (and its DirectML build) is MIT licensed.

## ppocr-v3-det.onnx and ppocr-v3-rec.onnx

- Models: PP-OCRv3 text detection and text recognition ("ch_PP-OCRv3_det_infer" and
  "ch_PP-OCRv3_rec_infer") from PaddleOCR, https://github.com/PaddlePaddle/PaddleOCR,
  in the ONNX form published with RapidOCR (rapidocr-onnxruntime 1.2.3,
  https://github.com/RapidAI/RapidOCR). The recogniser's character list is stored in the
  model's metadata. Used to read the code and name printed under catalogue swatches.
- SHA-256 `ppocr-v3-det.onnx`: `3439588c030faea393a54515f51e983d8e155b19a2e8aba7891934c1cf0de526`
- SHA-256 `ppocr-v3-rec.onnx`: `897a3ededb38fee0dae2c1ccee38241f37df202c9509e3abca02e9217c5ee615`
- Licence: Apache License 2.0 (allows commercial use and redistribution). Copyright (c) 2020
  PaddlePaddle Authors. The full licence text is in `LICENSE-Apache-2.0.txt`. The model files are
  unmodified.
