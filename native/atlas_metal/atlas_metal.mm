// Optional Metal compute kernels. No application/model state is held here.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <stdint.h>
#include <string.h>
#include <mutex>

static id<MTLDevice> device;
static id<MTLCommandQueue> queue;
static id<MTLComputePipelineState> smoothing,shading;
static std::once_flag initialized;
static const char *source=R"MSL(
#include <metal_stdlib>
using namespace metal;
struct Parameters {uint w,h;float weight,dlat,vert,az,alt;};
uint at(int r,int c,uint w,uint h) {
 if(r<0){r=0;c-=int(w/2);} else if(r>=int(h)){r=int(h)-1;c-=int(w/2);}
 c=(c%int(w)+int(w))%int(w);return uint(r)*w+uint(c);
}
kernel void smooth_sphere(device const float *a[[buffer(0)]],device float *b[[buffer(1)]],constant Parameters &p[[buffer(2)]],uint i[[thread_position_in_grid]]) {
 if(i>=p.w*p.h)return;int r=i/p.w,c=i%p.w;
 float cardinal=((a[at(r-1,c,p.w,p.h)]+a[at(r,c+1,p.w,p.h)])+a[at(r+1,c,p.w,p.h)])+a[at(r,c-1,p.w,p.h)];
 float diagonal=((a[at(r-1,c+1,p.w,p.h)]+a[at(r+1,c+1,p.w,p.h)])+a[at(r+1,c-1,p.w,p.h)])+a[at(r-1,c-1,p.w,p.h)];
 b[i]=a[i]*(1-p.weight)+(cardinal*.175f+diagonal*.075f)*p.weight;
}
kernel void hillshade_sphere(device const float *a[[buffer(0)]],device float *b[[buffer(1)]],constant Parameters &p[[buffer(2)]],device const float *dlon[[buffer(3)]],uint i[[thread_position_in_grid]]) {
 if(i>=p.w*p.h)return;int r=i/p.w,c=i%p.w;
 float dx=(a[at(r,c+1,p.w,p.h)]-a[at(r,c-1,p.w,p.h)])/(2*dlon[r]*1000)*p.vert;
 float dy=(a[at(r+1,c,p.w,p.h)]-a[at(r-1,c,p.w,p.h)])/(2*p.dlat*1000)*p.vert;
 float slope=atan(length(float2(dx,dy))),aspect=atan2(dy,-dx);
 b[i]=clamp(sin(p.alt)*cos(slope)+cos(p.alt)*sin(slope)*cos(p.az-aspect),0.f,1.f);
}
)MSL";

static void initialize() {
 @autoreleasepool {
  device=MTLCreateSystemDefaultDevice();if(!device)return;
  NSError *error=nil;MTLCompileOptions *options=[MTLCompileOptions new];options.fastMathEnabled=NO;
  id<MTLLibrary> library=[device newLibraryWithSource:[NSString stringWithUTF8String:source] options:options error:&error];
  if(!library)return;
  smoothing=[device newComputePipelineStateWithFunction:[library newFunctionWithName:@"smooth_sphere"] error:&error];
  shading=[device newComputePipelineStateWithFunction:[library newFunctionWithName:@"hillshade_sphere"] error:&error];
  queue=[device newCommandQueue];
 }
}
extern "C" int cvx_gpu_ready(){std::call_once(initialized,initialize);return device&&queue&&smoothing&&shading?1:0;}
extern "C" const char* cvx_gpu_name(){return cvx_gpu_ready()?[device.name UTF8String]:"unavailable";}
struct Parameters {uint32_t w,h;float weight,dlat,vert,az,alt;};
static int compute(const float *input,float *output,const float *dlon,Parameters p,int passes,bool shade) {
 if(!input||!output||!p.w||!p.h||p.w>8192||p.h>4096||passes<1||passes>128||!cvx_gpu_ready())return 0;
 @autoreleasepool {
  size_t bytes=size_t(p.w)*p.h*sizeof(float);
  id<MTLBuffer> a=[device newBufferWithBytes:input length:bytes options:MTLResourceStorageModeShared];
  id<MTLBuffer> b=[device newBufferWithLength:bytes options:MTLResourceStorageModeShared];
  id<MTLBuffer> metrics=shade?[device newBufferWithBytes:dlon length:p.h*sizeof(float) options:MTLResourceStorageModeShared]:nil;
  if(!a||!b||(shade&&!metrics))return 0;
  id<MTLCommandBuffer> commands=[queue commandBuffer];if(!commands)return 0;
  auto pipeline=shade?shading:smoothing;
  for(int pass=0;pass<passes;pass++) {
   // End each encoder: tracked buffers order the next ping-pong read after its write.
   id<MTLComputeCommandEncoder> encoder=[commands computeCommandEncoder];if(!encoder)return 0;
   [encoder setComputePipelineState:pipeline];[encoder setBuffer:a offset:0 atIndex:0];[encoder setBuffer:b offset:0 atIndex:1];
   [encoder setBytes:&p length:sizeof(p) atIndex:2];if(shade)[encoder setBuffer:metrics offset:0 atIndex:3];
   NSUInteger threads=MIN((NSUInteger)256,pipeline.maxTotalThreadsPerThreadgroup);
   [encoder dispatchThreads:MTLSizeMake(p.w*p.h,1,1) threadsPerThreadgroup:MTLSizeMake(threads,1,1)];
   [encoder endEncoding];auto temporary=a;a=b;b=temporary;
  }
  [commands commit];[commands waitUntilCompleted];if(commands.status!=MTLCommandBufferStatusCompleted)return 0;
  memcpy(output,a.contents,bytes);return 1;
 }
}
extern "C" int cvx_gpu_smooth(const float *input,float *output,uint32_t w,uint32_t h,int passes,float weight) {
 return compute(input,output,nullptr,{w,h,weight,0,0,0,0},passes,false);
}
extern "C" int cvx_gpu_hillshade(const float *input,float *output,const float *dlon,uint32_t w,uint32_t h,float dlat,float vert,float az,float alt) {
 if(!dlon)return 0;return compute(input,output,dlon,{w,h,0,dlat,vert,az,alt},1,true);
}
