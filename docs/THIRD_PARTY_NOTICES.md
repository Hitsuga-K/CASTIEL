# Third-party notices / сторонние компоненты

The CASTIEL Windows build uses independently licensed components. These notices do not select a license for CASTIEL itself.

| Component | Origin / precise version | License |
|---|---|---|
| Python | CPython 3.13 (build manifest records exact version) | PSF and bundled historic/third-party notices |
| PyInstaller | 6.22.3 | GPL with its bootloader distribution exception; see COPYING |
| Qt for Python / Shiboken6 | 6.12.1 | LGPLv3/GPLv3 alternative; LGPL distribution is intended |
| Qt Essentials libraries (QtCore, Gui, Widgets, SVG and dependencies in the actual bundle) | 6.12.1 | LGPLv3/GPLv3 or module-specific terms |
| llama.cpp | b13335, c873d177e151c955207439730fa5b6664d7ad5e0, official Windows CPU x64 archive | MIT, with upstream third-party library notices including LLVM OpenMP |
| Qwen3 0.6B GGUF | Qwen model quantized by bartowski, Q4_K_M | Original model Apache-2.0; redistribution must retain upstream license and attribution, note quantization |
| NSIS | 3.13 | NSIS license and component-specific terms in COPYING |

Actual license texts accompanying the build are in `licenses/`, with runtime-supplied notices also under `_internal/tools/llama.cpp/`.

## Origin and source availability

- [CPython](https://github.com/python/cpython), [PSF license](https://docs.python.org/3/license.html)
- [PyInstaller source](https://github.com/pyinstaller/pyinstaller/tree/v6.22.3), [license](https://pyinstaller.org/en/stable/license.html)
- [Qt 6.12.1 source modules](https://download.qt.io/official_releases/qt/6.12/6.12.1/submodules/), [PySide6 6.12.1 source](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.1-src/), [Qt LGPL requirements](https://www.qt.io/development/open-source-lgpl-obligations), [Qt for Python notices](https://doc.qt.io/qtforpython-6/licenses.html)
- [llama.cpp b13335](https://github.com/ggml-org/llama.cpp/releases/tag/b13335), [exact source](https://github.com/ggml-org/llama.cpp/tree/c873d177e151c955207439730fa5b6664d7ad5e0)
- [Qwen3 0.6B original model](https://huggingface.co/Qwen/Qwen3-0.6B/tree/c1899de289a04d12100db370d81485cdf75e47ca), [GGUF quantization pinned revision](https://huggingface.co/bartowski/Qwen_Qwen3-0.6B-GGUF/tree/f9184d8b4c371cb52af5b8cb3d38e55e3cf0f4a0). Model is a GGUF Q4_K_M quantization, not the original full-precision weights; the included file's published SHA256 is verified before packaging.
- [NSIS 3.13](https://sourceforge.net/projects/nsis/files/NSIS%203/3.13/)

The Qt/PySide libraries remain dynamically loadable in the onedir package; no anti-tamper mechanism prevents replacing compatible libraries. Users must be permitted to modify the LGPL libraries and reverse-engineer the combined work as needed for debugging those modifications.

**Public distribution gate:** Private QA builds are not for redistribution. The intentional tagged preview release attaches verified Qt and PySide corresponding-source archives to the same GitHub Release, alongside the setup, notice, license bundle and SHA256 list. Before publication the maintainer must audit the exact bundled libraries/plugins, retain their full copyright and license notices and source/build material, make the corresponding Qt/PySide source available under the maintainer's control alongside the binary (upstream links alone are not sufficient under Qt's guidance), and verify that the intended distribution complies with all applicable terms. Also verify the origin and redistribution rights of project artwork and model quantization; no CASTIEL project license has been selected here. The builder does not publish binaries or assert that public redistribution has already been cleared.

Public preview source asset checksums (official Qt release metadata):
- Qt 6.12.1 full source: `cedb7a6dd4aec5d1c9d03df46028a523c9a274869528a6f3041667f47d14966f`.
- Qt for Python/Shiboken 6.12.1 source: `0aa1cc6fccad1a3d326c01a793597d2c7cc9c81a9da2c2dd37e5d0bab04f2300`.
These are attached by the release workflow and retained under the maintainer's GitHub Release, not merely linked upstream. Qt attribution notices and original build/source material remain in the corresponding upstream source archives. Further redistribution of the binary must preserve the applicable license terms and provide corresponding source as required.
