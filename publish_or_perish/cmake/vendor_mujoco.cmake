# 大会モード (match_sim.py) が使う Python の mujoco を, パッケージの中に同梱する.
# mujoco は Ubuntu の apt に無く, rosdep の key も pip のもの (python3-mujoco-pip) しかないので, .deb は依存にできない.
# そこで PyPI の wheel (manylinux) を版と SHA256 を固定して取り, 展開して lib/<パッケージ>/vendor/python に入れる.
# match_sim.py は, import mujoco が失敗したときにここを探す (pip で入れた mujoco があればそちらを使う).
#
# 普通の bloom-generate rosdebian → fakeroot debian/rules binary で .deb が作れるよう, 取ってくるのは CMake の中で行う.
# 同梱しないとき (pip の mujoco を使う開発の環境など) は -DPOP_VENDOR_MUJOCO=OFF.
# numpy は apt の python3-numpy を使う (package.xml の exec_depend). import mujoco に要るのは mujoco と glfw だけ.

option(POP_VENDOR_MUJOCO "PyPI の mujoco の wheel を同梱する" ON)
set(POP_MUJOCO_VERSION "3.13.0" CACHE STRING "同梱する mujoco の版")
set(POP_GLFW_VERSION "2.10.2" CACHE STRING "同梱する glfw の版 (mujoco が import する)")

if(NOT POP_VENDOR_MUJOCO)
  return()
endif()

# wheel は CPU の種類で別. Ubuntu 24.04 の Python は 3.12 なので cp312 の wheel を取る
if(CMAKE_SYSTEM_PROCESSOR MATCHES "^(x86_64|AMD64|amd64)$")
  set(POP_MUJOCO_WHEEL_URL
    "https://files.pythonhosted.org/packages/32/14/585fc852dadf2d73250b45e9d5845624270ca526b723bc2a1c24e1305006/mujoco-3.13.0-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl"
    CACHE STRING "mujoco の wheel (x86_64)")
  set(POP_MUJOCO_WHEEL_SHA256 "c4ad24d902887dd9ec1ec5c7149a2d3cf62fb3f6e652a82d113e1ec3d6308ed5" CACHE STRING "")
  set(POP_GLFW_WHEEL_URL
    "https://files.pythonhosted.org/packages/69/84/1b98671314ea5f40397586b6cd14db913de3196333be558fdc177e61708f/glfw-2.10.2-py2.py3-none-manylinux_2_28_x86_64.whl"
    CACHE STRING "glfw の wheel (x86_64)")
  set(POP_GLFW_WHEEL_SHA256 "b860de3ca0686182483f98f3ddd12e660acf25b3e0d521450ec9a3f999f72a65" CACHE STRING "")
elseif(CMAKE_SYSTEM_PROCESSOR MATCHES "^(aarch64|arm64|ARM64)$")
  set(POP_MUJOCO_WHEEL_URL
    "https://files.pythonhosted.org/packages/eb/82/6e62cc389e67a3527c0feb1dbc56dcd0c6ee6e2d42396da89f1712bccd32/mujoco-3.13.0-cp312-cp312-manylinux_2_27_aarch64.manylinux_2_28_aarch64.whl"
    CACHE STRING "mujoco の wheel (aarch64)")
  set(POP_MUJOCO_WHEEL_SHA256 "ce292cdf888dcadf1d1440c3debfdd38519ea01d8e4376f86d1e7754bfe0b069" CACHE STRING "")
  set(POP_GLFW_WHEEL_URL
    "https://files.pythonhosted.org/packages/52/fc/29b4f1a8c8e33d8934781330a0845458b01da7f389d9fe6a3350e752b7f3/glfw-2.10.2-py2.py3-none-manylinux_2_28_aarch64.whl"
    CACHE STRING "glfw の wheel (aarch64)")
  set(POP_GLFW_WHEEL_SHA256 "7604425ec95665cc6a25c3ed7d07e9660d394a34472ceffaec0843c844e7b649" CACHE STRING "")
else()
  message(FATAL_ERROR "mujoco の wheel を用意していない CPU: ${CMAKE_SYSTEM_PROCESSOR}. -DPOP_VENDOR_MUJOCO=OFF にして pip で mujoco を入れる")
endif()

set(_pop_vendor_dir ${CMAKE_CURRENT_BINARY_DIR}/vendor/python)
set(_pop_wheel_dir ${CMAKE_CURRENT_BINARY_DIR}/vendor/wheels)

# url の wheel を取って (同じ SHA256 のものがあれば取り直さない) vendor/python に展開する
function(pop_fetch_wheel name url sha256)
  get_filename_component(_file "${url}" NAME)
  set(_path ${_pop_wheel_dir}/${_file})
  set(_ok FALSE)
  if(EXISTS ${_path})
    file(SHA256 ${_path} _have)
    if(_have STREQUAL sha256)
      set(_ok TRUE)
    endif()
  endif()
  if(NOT _ok)
    message(STATUS "${name} の wheel を取る: ${url}")
    file(DOWNLOAD "${url}" ${_path} EXPECTED_HASH SHA256=${sha256} STATUS _status TLS_VERIFY ON)
    list(GET _status 0 _code)
    if(NOT _code EQUAL 0)
      list(GET _status 1 _msg)
      file(REMOVE ${_path})
      message(FATAL_ERROR "${name} の wheel を取れなかった (${_msg}): ${url}\n"
        "ネットワークに繋がない環境では -DPOP_VENDOR_MUJOCO=OFF にして, pip で mujoco を入れる")
    endif()
  endif()
  # wheel は zip. 展開するとパッケージ (mujoco/ glfw/) と *.dist-info/ ができる
  file(ARCHIVE_EXTRACT INPUT ${_path} DESTINATION ${_pop_vendor_dir})
endfunction()

file(REMOVE_RECURSE ${_pop_vendor_dir})
pop_fetch_wheel(mujoco "${POP_MUJOCO_WHEEL_URL}" "${POP_MUJOCO_WHEEL_SHA256}")
pop_fetch_wheel(glfw "${POP_GLFW_WHEEL_URL}" "${POP_GLFW_WHEEL_SHA256}")
if(NOT EXISTS ${_pop_vendor_dir}/mujoco/__init__.py OR NOT EXISTS ${_pop_vendor_dir}/glfw/__init__.py)
  message(FATAL_ERROR "wheel を展開したが mujoco/ か glfw/ が無い: ${_pop_vendor_dir}")
endif()

install(DIRECTORY ${_pop_vendor_dir}/ DESTINATION lib/${PROJECT_NAME}/vendor/python USE_SOURCE_PERMISSIONS)

# .deb を作るとき, dpkg-shlibdeps は wheel の中の RPATH ($ORIGIN) をたどれず, mujoco の拡張モジュールが使う
# libmujoco.so.<版> を見つけられずに止まる. bloom の debian/rules は opt/<パッケージ>/lib を探す場所に渡すので,
# そこに symlink を置いて見つけられるようにする (LD_LIBRARY_PATH には入らない場所なので, ほかのパッケージの mujoco とはぶつからない)
set(_pop_libmujoco libmujoco.so.${POP_MUJOCO_VERSION})
if(NOT EXISTS ${_pop_vendor_dir}/mujoco/${_pop_libmujoco})
  message(FATAL_ERROR "wheel の中に ${_pop_libmujoco} が無い: ${_pop_vendor_dir}/mujoco")
endif()
install(CODE "
  set(_dir \"\$ENV{DESTDIR}\${CMAKE_INSTALL_PREFIX}/opt/${PROJECT_NAME}/lib\")
  file(MAKE_DIRECTORY \"\${_dir}\")
  file(CREATE_LINK ../../../lib/${PROJECT_NAME}/vendor/python/mujoco/${_pop_libmujoco} \"\${_dir}/${_pop_libmujoco}\" SYMBOLIC)
")
