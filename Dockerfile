# Base image. Python 3.11 or newer: yt-dlp needs it since 2026.10.26, and on 3.10 pip
# quietly keeps an old yt-dlp that YouTube no longer answers ("No video formats found").
FROM python:3.11-slim

# Install system dependencies, build tools, and libraries
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    wget \
    tar \
    xz-utils \
    fonts-liberation \
    fontconfig \
    build-essential \
    yasm \
    cmake \
    meson \
    ninja-build \
    nasm \
    libssl-dev \
    libvpx-dev \
    libx264-dev \
    libx265-dev \
    libnuma-dev \
    libmp3lame-dev \
    libopus-dev \
    libvorbis-dev \
    libtheora-dev \
    libspeex-dev \
    libfreetype6-dev \
    libfontconfig1-dev \
    libgnutls28-dev \
    libaom-dev \
    libdav1d-dev \
    librav1e-dev \
    libsvtav1enc-dev \
    libzimg-dev \
    libwebp-dev \
    git \
    pkg-config \
    autoconf \
    automake \
    libtool \
    libfribidi-dev \
    libharfbuzz-dev \
    libnss3 \
    libatk1.0-0 \
    libatk-bridge2.0-0 \
    libcups2 \
    libxcomposite1 \
    libxrandr2 \
    libxdamage1 \
    libgbm1 \
    libasound2 \
    libpangocairo-1.0-0 \
    libpangoft2-1.0-0 \
    libgtk-3-0 \
    && rm -rf /var/lib/apt/lists/*

# Install SRT from source (latest version using cmake)
RUN git clone https://github.com/Haivision/srt.git && \
    cd srt && \
    mkdir build && cd build && \
    cmake .. && \
    make -j$(nproc) && \
    make install && \
    cd ../.. && rm -rf srt

# Install SVT-AV1 0.9 from source on Intel/AMD, as before. On ARM (Apple chips, Ampere,
# Graviton, Raspberry Pi) FFmpeg uses Debian's own SVT-AV1 (libsvtav1enc-dev, above).
RUN if [ "$(dpkg --print-architecture)" = "amd64" ]; then \
      git clone https://gitlab.com/AOMediaCodec/SVT-AV1.git && \
      cd SVT-AV1 && \
      git checkout v0.9.0 && \
      cd Build && \
      cmake .. && \
      make -j$(nproc) && \
      make install && \
      cd ../.. && rm -rf SVT-AV1; \
    fi

# Install libvmaf from source
RUN git clone https://github.com/Netflix/vmaf.git && \
    cd vmaf/libvmaf && \
    meson build --buildtype release && \
    ninja -C build && \
    ninja -C build install && \
    cd ../.. && rm -rf vmaf && \
    ldconfig  # Update the dynamic linker cache

# Manually build and install fdk-aac (since it is not available via apt-get)
RUN git clone https://github.com/mstorsjo/fdk-aac && \
    cd fdk-aac && \
    autoreconf -fiv && \
    ./configure && \
    make -j$(nproc) && \
    make install && \
    cd .. && rm -rf fdk-aac

# Install libunibreak (required for ASS_FEATURE_WRAP_UNICODE)
RUN git clone https://github.com/adah1972/libunibreak.git && \
    cd libunibreak && \
    ./autogen.sh && \
    ./configure && \
    make -j$(nproc) && \
    make install && \
    ldconfig && \
    cd .. && rm -rf libunibreak

# Build and install libass with libunibreak support and ASS_FEATURE_WRAP_UNICODE enabled
RUN git clone https://github.com/libass/libass.git && \
    cd libass && \
    autoreconf -i && \
    ./configure --enable-libunibreak || { cat config.log; exit 1; } && \
    mkdir -p /app && echo "Config log located at: /app/config.log" && cp config.log /app/config.log && \
    make -j$(nproc) || { echo "Libass build failed"; exit 1; } && \
    make install && \
    ldconfig && \
    cd .. && rm -rf libass

# Build and install FFmpeg with all required features
RUN git clone https://git.ffmpeg.org/ffmpeg.git ffmpeg && \
    cd ffmpeg && \
    git checkout n7.0.2 && \
    # The system library folder is named after the processor (x86_64-linux-gnu or
    # aarch64-linux-gnu), so the same file builds for Intel/AMD and for ARM.
    LIBDIR="/usr/lib/$(gcc -dumpmachine)" && \
    PKG_CONFIG_PATH="$LIBDIR/pkgconfig:/usr/local/lib/pkgconfig" \
    CFLAGS="-I/usr/include/freetype2" \
    LDFLAGS="-L$LIBDIR" \
    ./configure --prefix=/usr/local \
        --enable-gpl \
        --enable-pthreads \
        --enable-neon \
        --enable-libaom \
        --enable-libdav1d \
        --enable-librav1e \
        --enable-libsvtav1 \
        --enable-libvmaf \
        --enable-libzimg \
        --enable-libx264 \
        --enable-libx265 \
        --enable-libvpx \
        --enable-libwebp \
        --enable-libmp3lame \
        --enable-libopus \
        --enable-libvorbis \
        --enable-libtheora \
        --enable-libspeex \
        --enable-libass \
        --enable-libfreetype \
        --enable-libharfbuzz \
        --enable-fontconfig \
        --enable-libsrt \
        --enable-filter=drawtext \
        --extra-cflags="-I/usr/include/freetype2 -I/usr/include/libpng16 -I/usr/include" \
        --extra-ldflags="-L$LIBDIR -lfreetype -lfontconfig" \
        --enable-gnutls \
    && make -j$(nproc) && \
    make install && \
    cd .. && rm -rf ffmpeg

# Add /usr/local/bin to PATH (if not already included)
ENV PATH="/usr/local/bin:${PATH}"

# Noto fonts for the scripts the fonts below lack (Devanagari, Thai, Bengali, Tamil, Hebrew,
# Korean, Japanese, Simplified Chinese and the rest), so captions in any language draw
# instead of showing empty boxes. Installed after the FFmpeg build so changing them never
# rebuilds it.
RUN apt-get update && apt-get install -y --no-install-recommends \
    fonts-noto-core \
    fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*

# Copy fonts into the custom fonts directory
COPY ./fonts /usr/share/fonts/custom

# Rebuild the font cache so that fontconfig can see the custom fonts
RUN fc-cache -f -v

# Node.js and HyperFrames (Apache-2.0, open source), which draws /v1/video/motion's pieces
# in the Chromium that Playwright installs below
COPY --from=node:22-bookworm-slim /usr/local/bin/node /usr/local/bin/node
COPY --from=node:22-bookworm-slim /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm && \
    npm install -g hyperframes@0.9.70 && \
    npm cache clean --force
ENV HYPERFRAMES_NO_TELEMETRY=1 \
    HYPERFRAMES_TELEMETRY_DISABLED=1 \
    HYPERFRAMES_SKIP_SKILLS=1 \
    DO_NOT_TRACK=1

# Set work directory
WORKDIR /app

# Set environment variable for Whisper cache
ENV WHISPER_CACHE_DIR="/app/whisper_cache"

# Create cache directory (no need for chown here yet)
RUN mkdir -p ${WHISPER_CACHE_DIR} 

# Copy the requirements file first to optimize caching
COPY requirements.txt .

# Install Python dependencies, upgrade pip 
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt && \
    pip install playwright

# Create the appuser 
RUN useradd -m appuser 

# Give appuser ownership of the /app directory (including whisper_cache)
RUN chown -R appuser:appuser /app

# Important: Switch to the appuser before downloading the model
USER appuser

# Download the faster-whisper model now so the first transcription does not wait for it
RUN python -c "import os; from faster_whisper import WhisperModel; WhisperModel(os.environ.get('WHISPER_MODEL', 'base'), device='cpu', compute_type='int8', download_root=os.environ['WHISPER_CACHE_DIR'])"

# Download the picture model for /v1/media/look (CLIP, about 150 MB, checked by SHA-256)
ENV LOOK_MODEL_DIR=/app/look_models
COPY models/look/fetch.py /tmp/fetch_look.py
RUN python /tmp/fetch_look.py ${LOOK_MODEL_DIR}

# Install Playwright Chromium browser as appuser
RUN playwright install chromium

# yt-dlp has to keep up with the sites it reads (YouTube changes every few weeks), so every
# build takes its newest release here. The build passes a new YTDLP_REFRESH each time, which
# reruns only this small step and leaves the layers above cached.
USER root
ARG YTDLP_REFRESH=none
RUN echo "yt-dlp refresh ${YTDLP_REFRESH}" && \
    pip install --no-cache-dir --upgrade "yt-dlp[default,curl-cffi]" && \
    python -c "import yt_dlp; print('yt-dlp', yt_dlp.version.__version__)"
USER appuser

# Copy the rest of the application code
COPY . .

# Expose the port the app runs on
EXPOSE 8080

# Set environment variables
ENV PYTHONUNBUFFERED=1

# run.sh starts Gunicorn, plus the Redis queue workers when REDIS_URL is set
CMD ["bash", "/app/run.sh"]
